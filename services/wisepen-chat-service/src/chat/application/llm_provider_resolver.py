from dataclasses import dataclass

from chat.core.providers.model_catalog import load_model_catalog
from chat.domain.entities.model import ModelFamily, ModelMetadata
from chat.domain.entities.provider import Provider, ProviderType
from chat.domain.error_codes import ChatErrorCode
from chat.domain.interfaces import FetchedModel, LLMProvider
from chat.domain.repositories.model_provider_binding_repo import ModelRequestInfo
from common.core.exceptions import ServiceException
from common.logger import error


@dataclass(frozen=True)
class ProviderTypeCatalogItem:
    provider_type: ProviderType
    display_name: str
    desc: str
    runtime_options_manifest: dict
    supports_model_fetch: bool


@dataclass(frozen=True)
class ResolvedFetchedModel:
    provider_model_name: str
    metadata: ModelMetadata
    remote_fields: tuple[str, ...]
    catalog_fields: tuple[str, ...]


_MODEL_METADATA_FIELDS = tuple(ModelMetadata.model_fields)


class LLMProviderResolver:
    """
    LLM Provider 解析器
    """

    def __init__(
        self,
        qwen_adapter: LLMProvider,
        openai_adapter: LLMProvider,
        anthropic_adapter: LLMProvider,
        gemini_adapter: LLMProvider,
        litellm_adapter: LLMProvider,
    ):
        self._qwen_adapter = qwen_adapter
        self._openai_adapter = openai_adapter
        self._anthropic_adapter = anthropic_adapter
        self._gemini_adapter = gemini_adapter
        self._litellm_adapter = litellm_adapter
        # Provider 类型目录以实际注册的适配器为准，避免接口与运行时支持范围不一致。
        self._providers = (
            qwen_adapter,
            openai_adapter,
            anthropic_adapter,
            gemini_adapter,
            litellm_adapter,
        )
        self._providers_by_type = {
            provider.provider_type: provider
            for provider in self._providers
        }

    def resolve(self, model_request: ModelRequestInfo) -> LLMProvider:
        provider_type = model_request.provider.type
        family = model_request.model.model_family
        if provider_type == ProviderType.ALIBABA and family == ModelFamily.QWEN:
            return self._qwen_adapter
        if provider_type == ProviderType.OPENAI and family == ModelFamily.GPT:
            return self._openai_adapter
        if provider_type == ProviderType.ANTHROPIC and family == ModelFamily.CLAUDE:
            return self._anthropic_adapter
        if provider_type == ProviderType.GOOGLE and family == ModelFamily.GEMINI:
            return self._gemini_adapter
        if provider_type == ProviderType.LITELLM_OPENAI_COMPATIBLE:
            return self._litellm_adapter
        # 不在这个模型搭配范围内，报错
        raise ServiceException(ChatErrorCode.MODEL_PROVIDER_TYPE_UNSUPPORTED)

    def runtime_options_manifest(self, provider_type: ProviderType) -> dict:
        provider = self._providers_by_type.get(provider_type)
        if provider is None:
            raise ServiceException(ChatErrorCode.MODEL_PROVIDER_TYPE_UNSUPPORTED)
        return provider.runtime_options_manifest()

    def default_model_family(self, provider_type: ProviderType) -> ModelFamily:
        provider = self._providers_by_type.get(provider_type)
        if provider is None:
            raise ServiceException(ChatErrorCode.MODEL_PROVIDER_TYPE_UNSUPPORTED)
        return provider.default_model_family

    async def fetch_models(self, provider_config: Provider) -> list[ResolvedFetchedModel]:
        provider = self._providers_by_type.get(provider_config.type)
        if provider is None or not provider.supports_model_fetch:
            raise ServiceException(ChatErrorCode.PROVIDER_MODEL_FETCH_UNSUPPORTED)

        try:
            fetched_models = await provider.fetch_models(provider_config)
        except Exception as exc:
            error(
                "provider model catalog fetch failed.",
                provider_id=str(provider_config.id),
                provider_type=provider_config.type.value,
                exc=exc,
            )
            raise ServiceException(ChatErrorCode.PROVIDER_MODEL_FETCH_FAILED) from exc

        resolved_models: list[ResolvedFetchedModel] = []
        seen_model_names: set[str] = set()
        for fetched_model in fetched_models:
            model_name = fetched_model.provider_model_name.strip()
            if not model_name or model_name in seen_model_names:
                continue
            seen_model_names.add(model_name)
            resolved_models.append(
                self._resolve_fetched_model(provider, model_name, fetched_model)
            )

        return resolved_models

    @staticmethod
    def _resolve_fetched_model(
        provider: LLMProvider,
        model_name: str,
        fetched_model: FetchedModel,
    ) -> ResolvedFetchedModel:
        """按远端元数据、本地模型目录、系统默认值的优先级补全模型配置"""
        catalog_entry = load_model_catalog().get(model_name)
        # 默认展示远端模型名，协议族则沿用当前 Provider 的默认值。
        defaults = ModelMetadata(
            display_name=model_name,
            model_family=provider.default_model_family,
        )
        values: dict = {}
        remote_fields: list[str] = []
        catalog_fields: list[str] = []

        for field_name in _MODEL_METADATA_FIELDS:
            # Provider 明确返回的值优先，并记录给前端展示数据来源。
            remote_value = getattr(fetched_model, field_name)
            if field_name == "display_name" and isinstance(remote_value, str):
                remote_value = remote_value.strip() or None
            if remote_value is not None:
                values[field_name] = remote_value
                remote_fields.append(field_name)
                continue

            # 远端缺失时尝试用内置的常见模型配置补全。
            catalog_value = (
                getattr(catalog_entry, field_name)
                if catalog_entry is not None else None
            )
            if catalog_value is not None:
                values[field_name] = catalog_value
                catalog_fields.append(field_name)
                continue

            # 两个来源都没有该字段时使用系统默认值，不计入来源字段。
            values[field_name] = getattr(defaults, field_name)

        return ResolvedFetchedModel(
            provider_model_name=model_name,
            metadata=ModelMetadata.model_validate(values),
            remote_fields=tuple(remote_fields),
            catalog_fields=tuple(catalog_fields),
        )

    def provider_type_catalog(self) -> list[ProviderTypeCatalogItem]:
        """返回前端创建 Provider 和配置模型映射所需的完整类型目录。"""
        return [
            ProviderTypeCatalogItem(
                provider_type=provider.provider_type,
                display_name=provider.display_name,
                desc=provider.desc,
                runtime_options_manifest=provider.runtime_options_manifest(),
                supports_model_fetch=provider.supports_model_fetch,
            )
            for provider in self._providers
        ]
