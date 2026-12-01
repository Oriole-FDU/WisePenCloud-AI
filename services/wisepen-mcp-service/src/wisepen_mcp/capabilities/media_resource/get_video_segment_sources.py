"""把视频指定区间解析为沙箱可下载的最小 HLS 分片集合"""
from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Any
from urllib.parse import parse_qs, urlparse

from common.core.exceptions import ServiceException
from common.mcp import (
    ToolMeta,
    ToolPolicyMeta,
    ToolRiskLevel,
    ToolSelectionMode,
    ToolUISpecMeta,
    wisepen_mcp_meta,
)
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import MediaClient


# 单次分析视频最长不能超过两分钟
_MAX_INTERVAL_MS = 120_000

# 限制分片返回数量（当前视频分片约为数秒一段），避免异常 manifest 把大量签名 URL 暴露给模型
_MAX_SEGMENT_COUNT = 64

# fMP4 的初始化段由 EXT-X-MAP 的 URI 属性声明
# Media 服务已把它改写为短时签名 URL
_MAP_URI_PATTERN = re.compile(r'URI="([^"]+)"')


def _playlist_seconds_to_milliseconds(seconds: Decimal) -> int:
    """把累计的 EXTINF 秒数转换为毫秒时间轴"""
    return int((seconds * 1000).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


# HLS manifest 是逐行文本协议：以 `#EXT-` 开头的行是指令，其余非空行通常是 URI
# master playlist 用 `#EXT-X-STREAM-INF` 描述一个码率档位，格式类似：
#
#   #EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=1280x720,CODECS="avc1.4d401f,mp4a.40.2"
#   getVideoPlaybackManifest?resourceId=...&manifestPath=720p.m3u8
#
# _parse_stream_inf_attributes 接收冒号后面的属性列表，把它解析为 属性名 -> 属性值 字典
# 属性之间使用逗号分隔，但 CODECS 等带引号的属性值内部也可能包含逗号，因此函数逐字符扫描，只在双引号外遇到逗号时结束当前属性
# 返回值供 master playlist 解析器读取带宽、分辨率和编码
def _parse_stream_inf_attributes(value: str) -> dict[str, str]:
    """解析 EXT-X-STREAM-INF 属性，同时保留 CODECS 等带引号、内部含逗号的值"""
    attributes: dict[str, str] = {}
    token: list[str] = []
    quoted = False
    # 末尾补逗号，让最后一个属性与中间属性走同一提交分支
    for character in f"{value},":
        if character == '"':
            # 引号内的逗号属于属性值，例如 CODECS="avc1...,mp4a..."，不能切分
            quoted = not quoted
        if character == "," and not quoted:
            key, separator, item = "".join(token).partition("=")
            # 忽略没有等号的非标准 token，后续必需字段校验会给出统一的 manifest 错误
            if separator:
                attributes[key.strip()] = item.strip().strip('"')
            token = []
        else:
            token.append(character)
    return attributes


# _parse_master_manifest 接收完整的 master playlist 文本，把每条 EXT-X-STREAM-INF 与它后面的第一条非注释 URI 配成一个 rendition
# 函数从属性中读取带宽、分辨率和编码，再从 URI 查询参数中提取 Media 服务认可的 manifestPath，最终返回全部可选 rendition
# 调用方随后按 bandwidth 选择最低码率档位，并携带对应 manifestPath 再次调用 Media 服务取得已签名的 media playlist
def _parse_master_manifest(text: str) -> list[dict[str, Any]]:
    """读取 master playlist 中的码率档位及其受保护子清单路径"""
    renditions: list[dict[str, Any]] = []
    pending: dict[str, str] | None = None
    for line in (line.strip() for line in text.splitlines() if line.strip()):
        if line.startswith("#EXT-X-STREAM-INF:"):
            # HLS 规定下一条非注释行才是该档位的 URI，因此先暂存属性
            pending = _parse_stream_inf_attributes(line.removeprefix("#EXT-X-STREAM-INF:"))
        elif not line.startswith("#") and pending is not None:
            # Media master 返回自身受鉴权接口，真正需要再次调用的是 manifestPath 参数
            paths = parse_qs(urlparse(line).query).get("manifestPath")
            bandwidth = pending.get("BANDWIDTH")

            # 缺少路径或带宽时无法安全选择 rendition
            if not paths or not bandwidth or not bandwidth.isdigit():
                raise ServiceException(McpErrorCode.MEDIA_RESPONSE_INVALID, "HLS master manifest contains an invalid rendition.")

            renditions.append({
                "bandwidth": int(bandwidth),
                "resolution": pending.get("RESOLUTION"),
                "codecs": pending.get("CODECS"),
                "manifest_path": paths[0],
            })
            # 一条 URI 只消费它前面的 STREAM-INF，防止后续普通行错误复用属性
            pending = None
    if not renditions:
        raise ServiceException(McpErrorCode.MEDIA_RESPONSE_INVALID, "HLS master manifest has no renditions.")
    return renditions


# HLS 通常分成两级 playlist
# master playlist：列出多个清晰度/码率档位，每个档位指向一份 media playlist
# media playlist：按播放顺序列出真正需要下载的媒体分片
#
# 本项目使用 fMP4 HLS，它的一份简化 media playlist 如下
#   #EXTM3U
#   #EXT-X-MAP:URI="https://.../init.mp4?..."
#   #EXTINF:4.004000,
#   https://.../segment-000.m4s?...
#   #EXTINF:3.996000,
#   https://.../segment-001.m4s?...
#   #EXT-X-ENDLIST
#
# `EXT-X-MAP` 指向初始化段。初始化段不代表某一段画面，而是保存 MP4 容器、轨道、编码等解码元数据
# 要播放任意 `.m4s` 媒体分片，都必须同时下载这份 init 文件
#
# 每条 `EXTINF` 描述“紧随其后的一个媒体 URI”的播放时长，单位是秒并且允许小数
# playlist 不直接给出每段在原视频里的开始时间，所以解析器从 0 开始累计 EXTINF 第一段覆盖 `[0, d0)`，第二段覆盖 `[d0, d0+d1)`，依此类推
# 这里用 Decimal 保存累计值，避免大量小数秒使用二进制浮点累加后让分片边界发生漂移
def _parse_media_manifest(
    text: str,
    *,
    requested_start_ms: int,
    requested_end_ms: int,
) -> tuple[str, list[dict[str, Any]]]:
    """从已签名 media playlist 中选出与请求半开区间相交的 init 和媒体分片"""
    init_url: str | None = None
    pending_duration: Decimal | None = None
    # media playlist 没有逐段绝对时间戳，必须按 EXTINF 从零累计出源视频时间轴
    elapsed = Decimal("0")
    selected: list[dict[str, Any]] = []
    segment_index = 0

    for line in (line.strip() for line in text.splitlines() if line.strip()):
        if line.startswith("#EXT-X-MAP:"):
            # 所选 fMP4 分片共享初始化段
            match = _MAP_URI_PATTERN.search(line)
            init_url = match.group(1) if match else None
        elif line.startswith("#EXTINF:"):
            # EXTINF 位于媒体 URI 前一行，先保存真实小数秒，等读到 URI 再形成完整分片
            try:
                pending_duration = Decimal(line.removeprefix("#EXTINF:").split(",", 1)[0])
            except Exception as exc:
                raise ServiceException(
                    McpErrorCode.MEDIA_RESPONSE_INVALID,
                    "HLS media manifest contains an invalid segment duration.",
                ) from exc

            # 零或负时长会破坏累计时间轴和相交判断
            if pending_duration <= 0:
                raise ServiceException(McpErrorCode.MEDIA_RESPONSE_INVALID, "HLS segment duration must be positive.")
        elif not line.startswith("#") and pending_duration is not None:
            # 先对累计边界取整，而不是独立取整每段时长，避免多段取整误差持续累积
            segment_start = _playlist_seconds_to_milliseconds(elapsed)
            elapsed += pending_duration
            segment_end = _playlist_seconds_to_milliseconds(elapsed)
            # 两个半开区间 [segment_start, segment_end) 与 [start, end) 相交的标准判定
            # 边界恰好相等时不选相邻分片，避免多下载一个完全无关的对象
            if segment_start < requested_end_ms and segment_end > requested_start_ms:
                selected.append({
                    "index": segment_index,
                    "start_ms": segment_start,
                    "end_ms": segment_end,
                    "duration_ms": segment_end - segment_start,
                    # 沙箱重建 playlist 时使用原始 EXTINF
                    "duration_seconds": format(pending_duration, "f"),
                    "url": line,
                })
            # 每个 EXTINF 只绑定紧随其后的一个媒体 URI
            pending_duration = None
            segment_index += 1

    # 缺 init 或请求区间没有任何媒体分片时，都无法生成可播放的本地 fMP4 playlist
    if init_url is None or not selected:
        raise ServiceException(
            McpErrorCode.MEDIA_RESPONSE_INVALID,
            "HLS media manifest does not cover the requested interval.",
        )
    return init_url, selected


def register_get_video_segment_sources_tool(mcp: FastMCP, media_client: MediaClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="get_video_segment_sources",
        policy=ToolPolicyMeta(
            expose_by_default=False,
            selection_mode=ToolSelectionMode.CONTEXTUAL,
            risk_level=ToolRiskLevel.LOW,
            timeout_seconds=30.0,
            persist_output=False,
            # 加载此工具需要加载内置的 video-analysis Skill
            required_allowed_builtin_skill_ids=("builtin:video-analysis",),
            max_output_chars=64_000,
        ),
        ui_spec=ToolUISpecMeta(
            display_name="解析视频区间分片",
            description="解析当前用户可见视频指定区间所需的短时 HLS 分片地址。",
        ),
        failure_reason="Video Segment Source Resolve Failed",
    ))
    @mcp.tool(
        name="get_video_segment_sources",
        description=(
            "Resolve the lowest-bandwidth HLS init segment and media segments needed for one short interval "
            "of a current-user-visible WisePen video. Use only inside the builtin video-analysis workflow. "
            "Write the structured result to a sandbox JSON file immediately; never quote signed URLs in the answer."
        ),
    )
    async def get_video_segment_sources(
        resource_id: Annotated[str, Field(min_length=1, description="WisePen VIDEO resource id.")],
        start_ms: Annotated[int, Field(ge=0, description="Inclusive original-video start in milliseconds.")],
        end_ms: Annotated[int, Field(gt=0, description="Exclusive original-video end in milliseconds.")],
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)
        resource_id = resource_id.strip()

        # 检查视频 start_ms 与 end_ms 的合法性
        if not resource_id or start_ms >= end_ms or end_ms - start_ms > _MAX_INTERVAL_MS:
            raise ServiceException(
                McpErrorCode.MEDIA_REQUEST_INVALID,
                f"video interval must satisfy 0 <= start_ms < end_ms and span at most {_MAX_INTERVAL_MS} ms.",
            )

        # 读取 playback
        playback = await media_client.get_playback(resource_id=resource_id)
        # 仅可分析 VIDEO 类型资源
        if str(playback.get("resourceType") or "").upper() != "VIDEO":
            raise ServiceException(McpErrorCode.MEDIA_REQUEST_INVALID, "resource is not a VIDEO.")

        try:
            duration_ms = int(playback["durationMs"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ServiceException(McpErrorCode.MEDIA_RESPONSE_INVALID, "media playback response has no valid durationMs.") from exc
        # end_ms 不能超过视频总时长
        if duration_ms <= 0 or end_ms > duration_ms:
            raise ServiceException(McpErrorCode.MEDIA_REQUEST_INVALID, "requested interval exceeds the video duration.")

        # 获取视频 manifest
        master = await media_client.get_video_manifest(resource_id=resource_id)

        # 分析任务优先降低下载量和转码成本，不需要播放器式自适应码率，因此固定取最小尺寸
        rendition = min(_parse_master_manifest(master), key=lambda item: item["bandwidth"])
        # 获取最小尺寸的视频 manifest
        media = await media_client.get_video_manifest(resource_id=resource_id, manifest_path=rendition["manifest_path"])
        init_url, segments = _parse_media_manifest(
            media,
            requested_start_ms=start_ms,
            requested_end_ms=end_ms,
        )

        # 异常高分片数时报错
        if len(segments) > _MAX_SEGMENT_COUNT:
            raise ServiceException(McpErrorCode.MEDIA_RESPONSE_INVALID, "requested interval resolves to too many HLS segments.")

        # 实际下载范围按 HLS 分片边界向两侧扩展
        selected_start_ms = segments[0]["start_ms"]
        selected_end_ms = segments[-1]["end_ms"]
        return {
            "resource_id": resource_id,
            "duration_ms": duration_ms,
            "requested_start_ms": start_ms,
            "requested_end_ms": end_ms,
            "selected_start_ms": selected_start_ms,
            "selected_end_ms": selected_end_ms,
            "rendition": rendition,
            # 以下 URL 只供 Skill 原样写入沙箱 JSON，禁止拼入自然语言回答或日志。
            "init_url": init_url,
            "segments": segments,
        }


__all__ = ["register_get_video_segment_sources_tool"]
