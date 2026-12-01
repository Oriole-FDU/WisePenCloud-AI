"""调用讯飞录音文件转写服务并返回源媒体时间轴上的音轨文本"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
from collections.abc import AsyncIterator
from typing import Annotated, Any, Literal

import httpx
from common.core.exceptions import ServiceException
from common.mcp import (
    ToolConfigSpecMeta,
    ToolMeta,
    ToolPolicyMeta,
    ToolRiskLevel,
    ToolUISpecMeta,
    wisepen_mcp_meta,
)
from mcp.server.fastmcp import Context, FastMCP
from pydantic import Field

from wisepen_mcp.capabilities.core.tool_metadata import get_tool_config_value
from wisepen_mcp.domain.error_codes import McpErrorCode


# 讯飞录音文件转写标准版的固定协议地址
_IFLYTEK_BASE_URL = "https://raasr.xfyun.cn/v2/api"

_REQUEST_TIMEOUT_SECONDS = 30.0
_WAIT_SECONDS = 300 # 在一次 MCP 调用内最多等待 5 分钟，超时后直接让本次工具调用失败
_POLL_SECONDS = 5 # 5 秒一次可确保 300 秒内查询不超过官方限制的 100 次

# app_id 和 secret_key 是用户侧 Tool 配置
_CONFIG = ToolConfigSpecMeta(
    config_schema={
        "type": "object",
        "properties": {
            "app_id": {"type": "string", "title": "App ID", "writeOnly": True},
            "secret_key": {"type": "string", "title": "Secret Key", "writeOnly": True},
        },
        "additionalProperties": False,
    },
    required_keys=("app_id", "secret_key"),
    secret_keys=("app_id", "secret_key"),
)


# 讯飞标准版接口不使用固定 Token，而是要求每次请求携带 appId、秒级时间戳 ts 和临时签名 signa
# signa 先对 appId + ts 计算 MD5，再以 secret_key 为密钥计算 HmacSHA1，最后进行 Base64 编码
# _signature 只负责这段确定性的签名计算，调用方负责保证参数中的 ts 与参与签名的 timestamp 完全一致
def _signature(app_id: str, secret_key: str, timestamp: int) -> str:
    # 官方签名公式：Base64(HmacSHA1(MD5(appId + ts), secretKey))
    digest = hashlib.md5(f"{app_id}{timestamp}".encode()).hexdigest()
    signed = hmac.new(secret_key.encode(), digest.encode(), hashlib.sha1).digest()
    return base64.b64encode(signed).decode("ascii")


# 讯飞 upload 接口要求业务参数全部放在 URL 查询参数中
# URL 外链模式通过 audioMode=urlLink 和 audioUrl 提交文件地址，请求体为空
# 文件流模式通过 audioMode=fileStream 声明上传方式，音频或视频文件字节放在请求体中，不携带 audioUrl
# _build_upload_query_params 组装两种模式共用的鉴权和转写参数，并按需加入 audioUrl
def _build_upload_query_params(
    *,
    app_id: str,
    secret_key: str,
    file_name: str,
    file_size: int,
    duration_ms: int,
    language: str,
    role_separation: bool,
    upload_mode: str,
    file_url: str | None = None,
) -> dict[str, Any]:
    # ts 必须与 signa 使用同一个秒级时间戳，不能在两个字段间重新取时间
    timestamp = int(time.time())
    params: dict[str, Any] = {
        "appId": app_id,
        "ts": timestamp,
        "signa": _signature(app_id, secret_key, timestamp),
        "fileName": file_name,
        "fileSize": file_size,
        "duration": duration_ms,
        "audioMode": upload_mode,
        "language": language,
        # roleType=1 需要账号已开通通用角色分离，否则保持 0
        "roleType": int(role_separation),
    }
    if file_url is not None:
        # audioUrl 只在 urlLink 模式出现，httpx 会负责查询参数的 URL Encode
        params["audioUrl"] = file_url
    return params


# 两种上传模式的参数要求不同
# URL 外链模式受讯飞 audioUrl 最大 512 字符限制，不需要真实 file_size
# 文件流模式必须提供源文件的真实 file_size，讯飞会核对声明长度与请求体实际长度
def _validate_arguments(
    *,
    file_url: str,
    upload_mode: Literal["url", "stream"],
    file_size: int | None,
) -> None:
    if not file_url:
        raise ServiceException(McpErrorCode.MEDIA_REQUEST_INVALID, "file_url is required.")
    # 512 是讯飞 audioUrl 字段的协议限制，不是本服务额外施加的 URL 策略
    if upload_mode == "url" and len(file_url) > 512:
        raise ServiceException(McpErrorCode.MEDIA_REQUEST_INVALID, "file_url exceeds 512 characters; use stream mode.")
    # 文件流模式会校验实际字节数，必须提供源文件的精确 size
    if upload_mode == "stream" and (file_size is None or file_size <= 0):
        raise ServiceException(McpErrorCode.MEDIA_REQUEST_INVALID, "file_size is required for stream mode.")


# 讯飞的 HTTP 成功只表示收到了响应，业务是否成功还要继续检查 JSON 中的 code
# _parse_iflytek_response_payload 统一处理 HTTP 错误和非 JSON 响应，具体业务 code 由上传或查询流程分别解释
def _parse_iflytek_response_payload(response: httpx.Response, action: str) -> dict[str, Any]:
    try:
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        raise ServiceException(McpErrorCode.MEDIA_PROCESS_REQUEST_FAILED, f"iFLYTEK {action} failed.") from exc
    if not isinstance(payload, dict):
        raise ServiceException(McpErrorCode.MEDIA_PROCESS_RESPONSE_INVALID, f"iFLYTEK {action} returned invalid JSON.")
    return payload


# 讯飞文件流模式不接受 chunked 上传，请求必须携带精确 Content-Length
# MCP 服务先从 file_url 获取音频或视频文件，再通过异步迭代器把收到的原始字节直接交给讯飞请求体
# 这个过程不会把整个文件聚合进内存或写入临时文件，同时会统计实际中继字节数并与 file_size 核对
async def _relay_source_file_bytes(response: httpx.Response, expected_size: int) -> AsyncIterator[bytes]:
    """把源文件响应直接中继给讯飞"""
    transferred = 0
    # 使用原始字节流，避免透明解压改变 Content-Length 对应的实际上传字节数
    async for chunk in response.aiter_raw():
        transferred += len(chunk)
        if transferred > expected_size:
            raise ServiceException(McpErrorCode.MEDIA_PROCESS_REQUEST_FAILED, "source file size differs from file_size.")
        yield chunk
    # 讯飞会比较 fileSize 与实际请求体长度，这里提前给出更明确的错误
    if transferred != expected_size:
        raise ServiceException(McpErrorCode.MEDIA_PROCESS_REQUEST_FAILED, "source file size differs from file_size.")


# 讯飞 upload 接口支持两种互斥的提交方式
# url 模式把 file_url 作为 audioUrl 交给讯飞拉取，官方不校验该模式的 fileSize，因此固定传 1
# stream 模式由 MCP 服务读取 file_url，并以非 chunked 请求把相同字节流中继给讯飞
# _submit_transcription_order 每次只执行调用方明确选择的模式并创建一个订单，不会在失败后自动切换模式再次创建订单
async def _submit_transcription_order(
    *,
    file_url: str,
    upload_mode: Literal["url", "stream"],
    file_name: str,
    file_size: int | None,
    duration_ms: int,
    language: str,
    role_separation: bool,
    app_id: str,
    secret_key: str,
) -> str:
    url = f"{_IFLYTEK_BASE_URL}/upload"
    timeout = httpx.Timeout(_REQUEST_TIMEOUT_SECONDS)
    common = dict(
        app_id=app_id,
        secret_key=secret_key,
        file_name=file_name,
        duration_ms=duration_ms,
        language=language,
        role_separation=role_separation,
    )
    if upload_mode == "url":
        # URL 外链模式只提交地址，官方明确说明该模式不校验 fileSize，因此固定传 1
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            response = await client.post(
                url,
                params=_build_upload_query_params(**common, file_size=1, upload_mode="urlLink", file_url=file_url),
                headers={"Content-Type": "application/json; charset=UTF-8"},
            )
    else:
        assert file_size is not None
        # 文件流模式先从 file_url 读取，再把同一字节流直接作为讯飞请求体发送
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, trust_env=False) as source_client:
            async with source_client.stream("GET", file_url) as source:
                source.raise_for_status()
                async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
                    response = await client.post(
                        url,
                        params=_build_upload_query_params(**common, file_size=file_size, upload_mode="fileStream"),
                        # 显式 Content-Length 可阻止 httpx 改用讯飞不接受的 chunked 上传
                        headers={"Content-Type": "application/octet-stream", "Content-Length": str(file_size)},
                        content=_relay_source_file_bytes(source, file_size),
                    )

    # 两种上传模式到这里都只产生一个订单，失败时不在工具内部自动创建第二个订单
    payload = _parse_iflytek_response_payload(response, "upload")
    if str(payload.get("code")) != "000000":
        raise ServiceException(
            McpErrorCode.MEDIA_PROCESS_REQUEST_FAILED,
            f"iFLYTEK rejected the upload: {payload.get('descInfo') or payload.get('code')}",
        )
    content = payload.get("content")
    order_id = content.get("orderId") if isinstance(content, dict) else None
    if not isinstance(order_id, str) or not order_id:
        raise ServiceException(McpErrorCode.MEDIA_PROCESS_RESPONSE_INVALID, "iFLYTEK upload response has no orderId.")
    return order_id


# 讯飞上传成功后只返回 orderId，转写任务在服务端异步执行，调用方需要继续请求 getResult
# 订单状态 0 表示已创建，3 表示处理中，4 表示已完成，26605 和 26682 也表示结果尚未准备好
# _wait_for_result 在当前 MCP 调用内完成轮询并直接返回最终 orderResult，模型无需保存或再次提交 orderId
# 轮询总时长受 _WAIT_SECONDS 限制，单次查询超时也不能超过剩余等待时间
async def _wait_for_result(order_id: str, app_id: str, secret_key: str) -> object:
    """在当前协程内等待异步订单并返回最终转写结果"""
    deadline = time.monotonic() + _WAIT_SECONDS
    async with httpx.AsyncClient(trust_env=False) as client:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ServiceException(McpErrorCode.MEDIA_PROCESS_REQUEST_FAILED, "iFLYTEK transcription timed out.")
            timestamp = int(time.time())
            response = await client.post(
                f"{_IFLYTEK_BASE_URL}/getResult",
                params={
                    "appId": app_id,
                    "ts": timestamp,
                    "signa": _signature(app_id, secret_key, timestamp),
                    "orderId": order_id,
                    "resultType": "transfer",
                },
                # 最后一次查询不能越过工具自己的总等待截止时间
                timeout=httpx.Timeout(min(_REQUEST_TIMEOUT_SECONDS, remaining)),
            )
            payload = _parse_iflytek_response_payload(response, "result query")
            code = str(payload.get("code"))
            if code == "000000":
                # code 成功只表示查询请求成功，仍需继续检查订单状态
                content = payload.get("content")
                order_info = content.get("orderInfo") if isinstance(content, dict) else None
                try:
                    status = int(order_info.get("status", 0)) if isinstance(order_info, dict) else 0
                except (TypeError, ValueError) as exc:
                    raise ServiceException(McpErrorCode.MEDIA_PROCESS_RESPONSE_INVALID, "invalid iFLYTEK order status.") from exc
                if status == 4:
                    return content.get("orderResult")
                if status not in {0, 3}:
                    raise ServiceException(McpErrorCode.MEDIA_PROCESS_REQUEST_FAILED, "iFLYTEK transcription failed.")
            # 26605 与 26682 继续轮询，其余业务错误立即失败
            elif code not in {"26605", "26682"}:
                raise ServiceException(
                    McpErrorCode.MEDIA_PROCESS_REQUEST_FAILED,
                    f"iFLYTEK result query failed: {payload.get('descInfo') or code}",
                )
            await asyncio.sleep(min(_POLL_SECONDS, max(0, deadline - time.monotonic())))


# getResult 的 orderResult 本身是一个 JSON 字符串，其中 lattice 或 lattice2 表示按语音停顿切分的转写片段
# 每个片段的 json_1best 又可能是 JSON 字符串或已经解析的对象，st.rt[].ws[] 保存词槽，cw[0] 是首选文字
# st.bg 和 st.ed 是片段在源文件内的相对毫秒，st.rl 是开启角色分离后返回的角色编号
# _parse_segments 依次拼接每个词槽的首选文字，并加上 timeline_offset_ms 转换为源媒体绝对时间
# lattice2 是未顺滑结果，响应不含 lattice2 时使用标准 lattice
#
# 例如 orderResult 解码后包含以下片段：
#
#   {
#     "lattice2": [{
#       "json_1best": {
#         "st": {
#           "bg": "50",
#           "ed": "1840",
#           "rl": "2",
#           "rt": [{"ws": [
#             {"cw": [{"w": "视频"}]},
#             {"cw": [{"w": "内容"}]}
#           ]}]
#         }
#       }
#     }]
#   }
#
# 当 timeline_offset_ms=10500 时，函数把词槽拼成“视频内容”，并返回：
#
#   [{
#     "start_ms": 10550,
#     "end_ms": 12340,
#     "speaker": "2",
#     "text": "视频内容"
#   }]
#
# 其中 10550 = 10500 + 50，12340 = 10500 + 1840，返回时间已经对应源媒体而不是输入文件的相对时间
# rl 缺失或为 0 时 speaker 返回 None
def _parse_segments(order_result: object, timeline_offset_ms: int) -> list[dict[str, Any]]:
    """解析讯飞 lattice 并转换为源媒体时间轴上的文本片段"""
    if not isinstance(order_result, str) or not order_result:
        raise ServiceException(McpErrorCode.MEDIA_PROCESS_RESPONSE_INVALID, "iFLYTEK result has no orderResult.")
    try:
        result = json.loads(order_result)
    except ValueError as exc:
        raise ServiceException(McpErrorCode.MEDIA_PROCESS_RESPONSE_INVALID, "iFLYTEK orderResult is invalid JSON.") from exc
    if not isinstance(result, dict):
        raise ServiceException(McpErrorCode.MEDIA_PROCESS_RESPONSE_INVALID, "iFLYTEK orderResult must be an object.")
    # 优先读取未顺滑的 lattice2，响应不含 lattice2 时读取标准 lattice
    entries = result.get("lattice2") or result.get("lattice") or []
    if not isinstance(entries, list):
        raise ServiceException(McpErrorCode.MEDIA_PROCESS_RESPONSE_INVALID, "iFLYTEK transcript lattice must be a list.")

    segments: list[dict[str, Any]] = []
    for entry in entries:
        best = entry.get("json_1best") if isinstance(entry, dict) else None
        # 标准 lattice 的 json_1best 是 JSON 字符串，lattice2 可能已经是对象
        if isinstance(best, str):
            try:
                best = json.loads(best)
            except ValueError:
                continue
        state = best.get("st") if isinstance(best, dict) else None
        if not isinstance(state, dict):
            continue
        # 每个词槽只取第一个候选，标点也由 w 字段原样保留
        words = []
        for rt in state.get("rt") or []:
            for word_slot in rt.get("ws") or []:
                candidates = word_slot.get("cw") or []
                if candidates and isinstance(candidates[0], dict) and isinstance(candidates[0].get("w"), str):
                    words.append(candidates[0]["w"])
        text = "".join(words).strip()
        if not text:
            continue
        try:
            start_ms = int(state.get("bg", entry.get("begin", 0)))
            end_ms = int(state.get("ed", entry.get("end", start_ms)))
        except (TypeError, ValueError):
            continue
        # rl=0 表示未分离出角色，不作为有效 speaker 返回
        role = state.get("rl")
        segments.append({
            # 讯飞返回输入文件相对毫秒，对外统一返回源媒体绝对毫秒
            "start_ms": timeline_offset_ms + start_ms,
            "end_ms": timeline_offset_ms + max(start_ms, end_ms),
            "speaker": str(role) if role not in (None, "", "0", 0) else None,
            "text": text,
        })
    return segments


def register_iflytek_transcribe_audio_track_tool(mcp: FastMCP) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="iflytek_transcribe_audio_track",
        policy=ToolPolicyMeta(
            expose_by_default=True,
            risk_level=ToolRiskLevel.MEDIUM,
            timeout_seconds=360.0,
            persist_output=True,
            max_output_chars=64_000,
        ),
        ui_spec=ToolUISpecMeta(
            display_name="讯飞音轨转写",
            description="转写音频或视频文件中的音轨，不分析视频画面。",
        ),
        config_spec=_CONFIG,
        failure_reason="iFLYTEK Audio Track Transcription Failed",
    ))
    @mcp.tool(
        name="iflytek_transcribe_audio_track",
        description=(
            "Synchronously transcribe the audio track of an audio or video file available at a temporary URL. "
            "This tool processes audio only and does not analyze video frames. Use URL mode for URLs up to "
            "512 characters or stream mode with the exact source file size."
        ),
    )
    async def iflytek_transcribe_audio_track(
        ctx: Context,
        file_url: Annotated[str, Field(min_length=1, description="Temporary URL of the audio or video source file.")],
        upload_mode: Annotated[Literal["url", "stream"], Field(description="How to deliver the source file.")],
        duration_ms: Annotated[int, Field(gt=0, le=120_000, description="Source file duration in milliseconds.")],
        timeline_offset_ms: Annotated[int, Field(ge=0, description="Source-media time represented by input time zero.")],
        file_size: Annotated[int | None, Field(description="Exact source file size; required for stream mode.")] = None,
        file_name: Annotated[str, Field(min_length=1, description="Source filename including its actual extension.")] = "media.mp4",
        language: Annotated[str, Field(min_length=1, description="iFLYTEK language code.")] = "cn",
        role_separation: bool = False,
    ) -> dict[str, Any]:
        app_id = str(get_tool_config_value(ctx, "app_id") or "").strip()
        secret_key = str(get_tool_config_value(ctx, "secret_key") or "").strip()
        if not app_id or not secret_key:
            raise ServiceException(McpErrorCode.MEDIA_REQUEST_INVALID, "iFLYTEK credentials are not configured.")
        _validate_arguments(
            file_url=file_url,
            upload_mode=upload_mode,
            file_size=file_size,
        )
        try:
            # 提交和轮询留在同一次工具调用内，模型不接触也不持久化 orderId
            order_id = await _submit_transcription_order(
                file_url=file_url,
                upload_mode=upload_mode,
                file_name=file_name,
                file_size=file_size,
                duration_ms=duration_ms,
                language=language,
                role_separation=role_separation,
                app_id=app_id,
                secret_key=secret_key,
            )
            segments = _parse_segments(
                await _wait_for_result(order_id, app_id, secret_key),
                timeline_offset_ms,
            )
        except ServiceException:
            raise
        except httpx.HTTPError as exc:
            raise ServiceException(McpErrorCode.MEDIA_PROCESS_REQUEST_FAILED, "iFLYTEK transcription request failed.") from exc
        return {
            "provider": "IFLYTEK",
            "text": "".join(segment["text"] for segment in segments),
            "segments": segments,
        }


__all__ = ["register_iflytek_transcribe_audio_track_tool"]
