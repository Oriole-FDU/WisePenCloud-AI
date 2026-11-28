from dataclasses import dataclass

from chat.domain.entities.model import ModelFamily
from chat.domain.entities.provider import ProviderType
from chat.domain.error_codes import ChatErrorCode
from chat.domain.interfaces import LLMProvider
from chat.domain.repositories.model_repo import ModelRequestInfo
from common.core.exceptions import ServiceException


@dataclass(frozen=True)
class ProviderTypeCatalogItem:
    provider_type: ProviderType
    display_name: str
    desc: str
    runtime_options_manifest: dict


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
            return LLMProvider.empty_runtime_options_manifest()
        return provider.runtime_options_manifest()

    def provider_type_catalog(self) -> list[ProviderTypeCatalogItem]:
        """返回前端创建 Provider 和配置模型映射所需的完整类型目录。"""
        return [
            ProviderTypeCatalogItem(
                provider_type=provider.provider_type,
                display_name=provider.display_name,
                desc=provider.desc,
                runtime_options_manifest=provider.runtime_options_manifest(),
            )
            for provider in self._providers
        ]
