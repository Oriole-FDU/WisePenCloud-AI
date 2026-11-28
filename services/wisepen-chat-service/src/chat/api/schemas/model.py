from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from chat.domain.entities.model import ModelFamily, ModelScope
from chat.domain.entities.provider import ProviderScope, ProviderType


class ProviderResponse(BaseModel):
    id: str
    name: str
    base_url: Optional[str] = None
    api_key_fingerprint: Optional[str] = None
    scope: ProviderScope
    type: ProviderType
    is_active: bool
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    billable_tokens: int


class ProviderTypeResponse(BaseModel):
    type: ProviderType
    display_name: str
    desc: str
    runtime_options_manifest: Dict = Field(default_factory=dict)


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


class ModelResponse(BaseModel):
    id: str
    scope: ModelScope
    display_name: str
    model_family: ModelFamily
    support_thinking: bool
    support_vision: bool
    support_tools: bool
    context_window_tokens: Optional[int] = None
    max_output_tokens: Optional[int] = None
    is_active: bool
    mappings: List[ModelProviderMappingResponse] | None = Field(default_factory=list)


class AvailableModelsResponse(BaseModel):
    system_models: List[ModelResponse] = Field(default_factory=list)
    user_models: List[ModelResponse] = Field(default_factory=list)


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

class CreateUserModelRequest(BaseModel):
    display_name: str
    model_family: ModelFamily = ModelFamily.GENERIC
    support_thinking: bool = False
    support_vision: bool = False
    support_tools: bool = True
    context_window_tokens: Optional[int] = None
    max_output_tokens: Optional[int] = None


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
