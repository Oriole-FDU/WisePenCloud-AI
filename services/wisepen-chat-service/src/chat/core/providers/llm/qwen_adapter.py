import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional

import dashscope
import httpx

from chat.domain.entities import ChatMessage, Role
from chat.domain.entities.model import ModelFamily
from chat.domain.entities.provider import Provider, ProviderType
from chat.domain.error_codes import ChatErrorCode
from chat.domain.interfaces import FetchedModel, LLMProvider
from chat.domain.interfaces.llm import LLMEventType, LLMStreamEvent, TokenUsage, TokenUsageSource
from chat.domain.entities.message import ToolCallMessage
from chat.domain.repositories.model_repo import ModelRequestInfo
from common.core.exceptions import ServiceException

from .utils import json_object, read_provider_value, without_none

_DASHSCOPE_MODEL_API_BASE_URL = "https://dashscope.aliyuncs.com/api/v1"


def _positive_int(value: Any) -> int | None:
    return int(value) if value is not None and int(value) > 0 else None


class QwenAdapter(LLMProvider):
    """
    Qwen 官方阿里云百炼 DashScope Python SDK 适配器
    """

    @property
    def provider_type(self) -> ProviderType:
        return ProviderType.ALIBABA

    @property
    def display_name(self) -> str:
        return "阿里云 DashScope API"

    @property
    def desc(self) -> str:
        return "通过阿里云百炼官方 DashScope API 调用通义千问系列模型时使用此提供者"

    @property
    def default_model_family(self) -> ModelFamily:
        return ModelFamily.QWEN

    @property
    def supports_model_fetch(self) -> bool:
        return True

    async def fetch_models(self, provider: Provider) -> list[FetchedModel]:
        base_url = (provider.base_url or _DASHSCOPE_MODEL_API_BASE_URL).rstrip("/")
        url = base_url if base_url.endswith("/models") else f"{base_url}/models"
        headers = {"Authorization": f"Bearer {provider.api_key}"}
        models: list[FetchedModel] = []
        seen: set[str] = set()
        page_size = 100

        async with httpx.AsyncClient(timeout=30.0) as client:
            for page_no in range(1, 101):
                response = await client.get(
                    url,
                    headers=headers,
                    params={
                        "page_no": page_no,
                        "page_size": page_size,
                        "capabilities": "TG",
                        "providers": "qwen",
                    },
                )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("DashScope model catalog returned an invalid response")
                if payload.get("success") is False:
                    raise RuntimeError("DashScope model catalog request was rejected")

                output = payload.get("output")
                if isinstance(payload.get("data"), list):
                    items = payload["data"]
                elif isinstance(output, dict):
                    items = (
                        output.get("models")
                        or output.get("data")
                        or output.get("model_list")
                        or []
                    )
                elif output is None:
                    raise ValueError("DashScope model catalog response has no model list")
                else:
                    items = []

                new_count = 0
                for item in items:
                    model_name = (
                        read_provider_value(item, "id")
                        or read_provider_value(item, "model")
                        or read_provider_value(item, "name")
                    )
                    if not model_name:
                        continue
                    model_name = str(model_name).removeprefix("models/")
                    if model_name in seen: continue
                    seen.add(model_name)
                    capabilities = read_provider_value(item, "capabilities")
                    features = read_provider_value(item, "features")
                    model_info = read_provider_value(item, "model_info")
                    models.append(
                        FetchedModel(
                            provider_model_name=model_name,
                            display_name=read_provider_value(item, "name"),
                            model_family=ModelFamily.QWEN,
                            support_thinking=(
                                "Reasoning" in capabilities
                                if isinstance(capabilities, list) else None
                            ),
                            support_vision=(
                                "VU" in capabilities
                                if isinstance(capabilities, list) else None
                            ),
                            support_tools=(
                                "function-calling" in features
                                if isinstance(features, list) else None
                            ),
                            context_window_tokens=_positive_int(
                                read_provider_value(model_info, "context_window")
                            ),
                            max_output_tokens=_positive_int(
                                read_provider_value(model_info, "max_output_tokens")
                            ),
                        )
                    )
                    new_count += 1

                total = read_provider_value(output, "total") if output else None
                if not items or new_count == 0:
                    break
                if total is not None and len(models) >= int(total):
                    break
                if total is None and len(items) < page_size:
                    break

        return models

    def runtime_options_manifest(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "json_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "temperature": {"type": "number", "minimum": 0, "exclusiveMaximum": 2},
                    "top_p": {"type": "number", "exclusiveMinimum": 0, "maximum": 1},
                    "top_k": {"type": "integer", "minimum": 0},
                    "enable_thinking": {"type": "boolean"},
                    "thinking_budget": {"type": "integer", "minimum": 0},
                    "presence_penalty": {"type": "number", "minimum": -2, "maximum": 2},
                    "repetition_penalty": {"type": "number", "minimum": 0},
                    "seed": {"type": "integer"},
                },
            },
            "defaults": {
                "temperature": 0.7,
                "enable_thinking": True,
            },
            "ui_schema": {
                "order": [
                    "/temperature",
                    "/top_p",
                    "/top_k",
                    "/enable_thinking",
                    "/thinking_budget",
                    "/presence_penalty",
                    "/repetition_penalty",
                    "/seed",
                ],
                "fields": {
                    "/temperature": {"label": "温度", "widget": "slider", "step": 0.1},
                    "/top_p": {"label": "Top P", "widget": "slider", "step": 0.05},
                    "/top_k": {"label": "Top K", "widget": "number", "step": 1},
                    "/enable_thinking": {"label": "启用思考", "widget": "switch"},
                    "/thinking_budget": {"label": "思考 Token 预算", "widget": "number", "step": 1},
                    "/presence_penalty": {"label": "存在惩罚", "widget": "number", "step": 0.1},
                    "/repetition_penalty": {"label": "重复惩罚", "widget": "number", "step": 0.1},
                    "/seed": {"label": "随机种子", "widget": "number", "step": 1},
                },
            },
        }

    async def stream_chat_completion(
        self,
        messages: List[ChatMessage],
        model_request: ModelRequestInfo,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> AsyncGenerator[LLMStreamEvent, None]:
        # DashScope 的调用接口由模型能力决定；视觉模型即使本轮没有图片，也必须使用多模态协议。
        qwen_messages = self._qwen_messages_formatter(
            messages,
            multimodal=model_request.model.support_vision,
        )

        client = dashscope.AsyncClient(
            **without_none({
                "api_key": model_request.api_key, # 鉴权密钥
                # 通过 base_url 覆盖默认 endpoint，未配置时保留 SDK 默认地址
                "base_url": model_request.base_url,
            })
        )

        # 设置请求参数
        request_kwargs: dict[str, Any] = {
            "model": model_request.model_name, # 模型名
            "messages": qwen_messages, # 消息
            "stream": True,
            "incremental_output": True,
            "tools": tools, # Qwen function calling 使用 OpenAI-compatible tools schema，无需转换
            **model_request.runtime_options,
        }

        assistant_text = ""
        reasoning_text = ""
        tool_calls: list[ToolCallMessage] = []
        tool_call_payloads = []
        tool_acc: dict[int, dict[str, str]] = {}
        usage_payload = {}
        try:
            # 视觉模型即使当前消息只有文本，也必须显式使用多模态 endpoint
            resource = (
                client.multimodal.chat
                if model_request.model.support_vision
                else client.chat.completions
            )
            responses = await resource.create(**without_none(request_kwargs))
            async for response in responses:
                status_code = read_provider_value(response, "status_code")
                if status_code and int(status_code) >= 400:
                    code = read_provider_value(response, "code", "")
                    message = read_provider_value(response, "message", "DashScope request failed")
                    raise ServiceException(
                        ChatErrorCode.LLM_GENERATION_FAILED,
                        custom_msg=(
                            f"Qwen Provider Error: status={status_code}, "
                            f"code={code}, message={message}"
                        ),
                    )

                # DashScope 2.x 流式 usage 通常在最后一个 chunk 更新
                usage = read_provider_value(response, "usage", {}) or {}
                if usage:
                    usage_payload = usage

                # Qwen response 里通常有 choices，当前只取第一个
                choices = read_provider_value(response, "choices", []) or []
                if not choices:
                    continue
                message = read_provider_value(choices[0], "delta", {}) or {}
                # 思考增量
                reasoning = read_provider_value(message, "reasoning_content")
                if reasoning:
                    reasoning_text += reasoning
                    yield LLMStreamEvent(type=LLMEventType.REASONING_DELTA, delta=reasoning) # 传递 LLMStreamEvent REASONING_DELTA
                # 文本增量
                content = read_provider_value(message, "content")
                if isinstance(content, list):
                    content = "".join(
                        str(read_provider_value(part, "text", "") or "")
                        for part in content
                    )
                if content:
                    assistant_text += content
                    yield LLMStreamEvent(type=LLMEventType.TEXT_DELTA, delta=content) # 传递 LLMStreamEvent TEXT_DELTA

                # message.tool_calls 是流式增量；按 index 累积后才能得到完整的 function.arguments
                # https://help.aliyun.com/zh/model-studio/qwen-api-via-dashscope
                for call in read_provider_value(message, "tool_calls", []) or []:
                    payload = call if isinstance(call, dict) else call.model_dump(exclude_none=True)

                    # 按 index 累积 tool_call 增量片段
                    function = payload.get("function", {})
                    index = int(payload.get("index") or 0)
                    acc = tool_acc.setdefault(index, {"id": "", "name": "", "arguments": ""})
                    if payload.get("id"):
                        acc["id"] = payload["id"]
                    if function.get("name"):
                        acc["name"] += function["name"]
                    if function.get("arguments"):
                        acc["arguments"] += function["arguments"]
        except ServiceException:
            raise
        except Exception as e:
            raise ServiceException(ChatErrorCode.LLM_GENERATION_FAILED, custom_msg=f"Qwen Provider Error: {e}")
        finally:
            await client.aclose()

        for index in sorted(tool_acc):
            acc = tool_acc[index]
            call_id = acc["id"] or f"call_{uuid.uuid4().hex}"
            # 保存完整 tool_call 原生块
            tool_call_payloads.append({
                "id": call_id,
                "type": "function",
                "function": {"name": acc["name"], "arguments": acc["arguments"]},
            })
            tool_calls.append(ToolCallMessage(
                call_id=call_id,
                name=acc["name"],
                arguments=json_object(acc["arguments"]),
            ))

        # 计费
        if usage_payload: # 传递 LLMStreamEvent USAGE
            input_tokens = int(read_provider_value(usage_payload, "input_tokens", 0) or 0)
            output_tokens = int(read_provider_value(usage_payload, "output_tokens", 0) or 0)
            input_details = (read_provider_value(usage_payload, "prompt_tokens_details", {}) or {})
            cached_input_tokens = int(read_provider_value(input_details, "cached_tokens", 0) or 0)

            total_tokens = int(read_provider_value(usage_payload, "total_tokens", 0) or 0) # 在 input_tokens 与 output_tokens 不可用时备用

            if input_tokens or output_tokens:
                yield LLMStreamEvent(
                    type=LLMEventType.USAGE,
                    usage=TokenUsage(
                        input_tokens=input_tokens,
                        cached_input_tokens=cached_input_tokens,
                        output_tokens=output_tokens,
                    ),
                )
            elif total_tokens:
                yield LLMStreamEvent(type=LLMEventType.USAGE, usage=TokenUsage(output_tokens=total_tokens))

        # 解析工具调用
        if tool_calls: # 传递 LLMStreamEvent TOOL_CALLS
            yield LLMStreamEvent(type=LLMEventType.TOOL_CALLS, tool_calls=tool_calls)

        # 保存 Qwen 原生 assistant message，供下一轮协议回放
        assistant_message = {
            "role": "assistant",
            "content": assistant_text or None,
            "reasoning_content": reasoning_text or None,
        }
        if tool_call_payloads:
            assistant_message["tool_calls"] = tool_call_payloads
        yield LLMStreamEvent(type=LLMEventType.STATE, provider_payload={"message": assistant_message})

    @staticmethod
    def _qwen_messages_formatter(
        messages: List[ChatMessage],
        multimodal: bool = False,
    ) -> List[Dict[str, Any]]:
        # DashScope 使用 OpenAI-compatible messages，工具结果是 role="tool" message
        result = []
        for msg in messages:
            # 只回放 Qwen 自己保存的 assistant 原生消息，其他 provider payload 只能降级为可见文本
            if msg.role == Role.ASSISTANT and msg.model_info and msg.model_info.provider_type == ProviderType.ALIBABA and msg.provider_payload:
                provider_message = dict(msg.provider_payload["message"])
                if multimodal and not isinstance(provider_message.get("content"), list):
                    provider_message["content"] = [{"text": provider_message.get("content") or ""}]
                result.append(provider_message)
                continue
            if msg.role == Role.TOOL:
                # Qwen 工具结果使用 OpenAI-compatible 的 role="tool" message
                content: Any = msg.content or ""
                if multimodal:
                    content = [{"text": msg.content or ""}]
                    content.extend({"image": f"data:{img.media_type};base64,{img.base64_data}"} for img in msg.imgs)
                result.append({
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id, "name": msg.tool_name, "content": content or "",
                })
                continue
            # 对于用户消息，或其他非 Qwen 提供的消息
            content: Any = msg.content or ""
            if multimodal:
                content = [{"text": msg.content or ""}]
                content.extend({"image": f"data:{img.media_type};base64,{img.base64_data}"} for img in msg.imgs)
            result.append({
                "role": msg.role.value,
                "content": content,
            })
        return result
