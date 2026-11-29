from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from chat.domain.entities.model import ModelFamily, ModelMetadata, ModelScope
from chat.domain.entities.provider import ProviderScope, ProviderType


class ProviderSummaryResponse(BaseModel):
    id: str
    name: Optional[str] = None
    scope: ProviderScope
    type: ProviderType
    is_active: bool


class ProviderResponse(ProviderSummaryResponse):
    name: str
    base_url: Optional[str] = None
    api_key_fingerprint: Optional[str] = None
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    billable_tokens: int


class ProviderTypeResponse(BaseModel):
    type: ProviderType
    display_name: str
    desc: str
    runtime_options_manifest: Dict = Field(default_factory=dict)
    supports_model_fetch: bool = False


class ListProviderTypesResponse(BaseModel):
    provider_types: List[ProviderTypeResponse] = Field(default_factory=list)


class ModelProviderMappingResponse(BaseModel):
    model_id: str
    provider_id: str
    provider_name: Optional[str] = None
    provider_model_name: str
    input_billing_ratio: str
    cached_input_billing_ratio: str
    output_billing_ratio: str
    supported_runtime_option_paths: Optional[List[str]] = None
    support_runtime_options: Dict = Field(default_factory=dict)
    is_preferred: bool
    is_active: bool
    priority: int


class ModelSummaryResponse(ModelMetadata):
    id: str
    scope: ModelScope
    is_active: bool


class ModelResponse(ModelSummaryResponse):
    pass


class AvailableModelResponse(ModelResponse):
    mappings: List[ModelProviderMappingResponse] = Field(default_factory=list)


class ModelProviderBindingResponse(BaseModel):
    model: ModelSummaryResponse
    provider: ProviderSummaryResponse
    mapping: ModelProviderMappingResponse


class ListModelProviderBindingsResponse(BaseModel):
    bindings: List[ModelProviderBindingResponse] = Field(default_factory=list)


class AvailableModelsResponse(BaseModel):
    system_models: List[AvailableModelResponse] = Field(default_factory=list)
    user_models: List[AvailableModelResponse] = Field(default_factory=list)


class ListModelsResponse(BaseModel):
    models: List[ModelResponse] = Field(default_factory=list)


class ListUserProvidersResponse(BaseModel):
    providers: List[ProviderResponse] = Field(default_factory=list)


class CreateUserProviderRequest(BaseModel):
    name: str
    type: ProviderType
    api_key: str
    base_url: Optional[str] = None
    is_active: bool = True


class UpdateUserProviderRequest(BaseModel):
    provider_id: str
    name: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    type: Optional[ProviderType] = None
    is_active: Optional[bool] = None


class DeleteUserProviderRequest(BaseModel):
    provider_id: str


class FetchProviderModelsRequest(BaseModel):
    provider_id: str


class FetchedProviderModel(ModelMetadata):
    provider_model_name: str
    remote_fields: List[str] = Field(default_factory=list)
    catalog_fields: List[str] = Field(default_factory=list)
    already_imported: bool = False
    imported_model_id: Optional[str] = None


class FetchProviderModelsResponse(BaseModel):
    models: List[FetchedProviderModel] = Field(default_factory=list)


class ImportProviderModel(ModelMetadata):
    provider_model_name: str
    context_window_tokens: Optional[int] = Field(default=None, gt=0)
    max_output_tokens: Optional[int] = Field(default=None, gt=0)

    @field_validator("provider_model_name", "display_name")
    @classmethod
    def validate_non_empty_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("model name must not be blank")
        return value


class ImportProviderModelsRequest(BaseModel):
    provider_id: str
    models: List[ImportProviderModel] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_models(self):
        provider_model_names = [model.provider_model_name for model in self.models]
        if len(provider_model_names) != len(set(provider_model_names)):
            raise ValueError("provider_model_name must be unique")
        return self


class ImportedProviderModelResponse(BaseModel):
    id: str
    display_name: str


class ImportProviderModelsResponse(BaseModel):
    created_count: int = 0
    skipped_count: int = 0
    models: List[ImportedProviderModelResponse] = Field(default_factory=list)


class CreateUserModelRequest(ModelMetadata):
    pass


class UpdateUserModelRequest(BaseModel):
    model_id: str
    display_name: Optional[str] = None
    model_family: Optional[ModelFamily] = None
    support_thinking: Optional[bool] = None
    support_vision: Optional[bool] = None
    support_tools: Optional[bool] = None
    context_window_tokens: Optional[int] = None
    max_output_tokens: Optional[int] = None
    is_active: Optional[bool] = None


class DeleteUserModelRequest(BaseModel):
    model_id: str


class BindModelProviderRequest(BaseModel):
    model_id: str
    provider_id: str
    provider_model_name: str
    input_billing_ratio: str = "1"
    cached_input_billing_ratio: str = "1"
    output_billing_ratio: str = "1"
    supported_runtime_option_paths: Optional[List[str]] = None
    is_preferred: bool = True
    is_active: bool = True


class UnbindModelProviderRequest(BaseModel):
    model_id: str
    provider_id: str
