import json
from typing import Any, Dict, Optional

from openai import AsyncOpenAI

from chat.domain.interfaces import FetchedModel


def dump_provider_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool, list, dict)):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return json.loads(json.dumps(value, default=str, ensure_ascii=False))


def read_provider_value(value: Any, key: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(key, default)
    return getattr(value, key, default)


def without_none(payload: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in payload.items() if value is not None}


def json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value:
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


async def fetch_openai_compatible_models(
    api_key: str,
    base_url: Optional[str] = None,
) -> list[FetchedModel]:
    """通过 OpenAI-compatible Models API 获取模型目录"""
    client_kwargs: dict[str, Any] = {"api_key": api_key}
    if base_url:
        client_kwargs["base_url"] = base_url
    client = AsyncOpenAI(**client_kwargs)
    try:
        models: list[FetchedModel] = []
        async for item in client.models.list():
            model_id = read_provider_value(item, "id")
            if model_id:
                models.append(FetchedModel(provider_model_name=str(model_id)))
        return models
    finally:
        await client.close()
