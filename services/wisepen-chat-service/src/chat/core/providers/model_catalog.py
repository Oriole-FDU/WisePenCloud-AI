import json
from functools import lru_cache
from importlib.resources import files
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from chat.domain.entities.model import ModelFamily


class ModelCatalogEntry(BaseModel):
    """本地模型目录中的可选兜底配置"""

    model_config = ConfigDict(extra="forbid")

    display_name: str | None = None
    model_family: ModelFamily | None = None
    support_thinking: bool | None = None
    support_vision: bool | None = None
    support_tools: bool | None = None
    context_window_tokens: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)


@lru_cache(maxsize=1)
def load_model_catalog() -> dict[str, ModelCatalogEntry]:
    """加载按 Provider 模型名精确匹配的内置模型目录"""
    catalog_path = files("chat.core.providers").joinpath("model_catalog.json")
    payload: dict[str, Any] = json.loads(catalog_path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported model catalog schema_version")

    models = payload.get("models")
    if not isinstance(models, dict):
        raise ValueError("model catalog must contain a models object")

    return {
        model_name: ModelCatalogEntry.model_validate(metadata)
        for model_name, metadata in models.items()
    }
