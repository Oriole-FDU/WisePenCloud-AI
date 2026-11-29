from decimal import Decimal
from typing import Dict

from beanie import PydanticObjectId
from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Query

from chat.api.schemas.model import (
    AvailableModelResponse,
    AvailableModelsResponse,
    BindModelProviderRequest,
    CreateUserModelRequest,
    CreateUserProviderRequest,
    DeleteUserModelRequest,
    DeleteUserProviderRequest,
    FetchProviderModelsRequest,
    FetchProviderModelsResponse,
    FetchedProviderModel,
    ImportProviderModelsRequest,
    ImportProviderModelsResponse,
    ImportedProviderModelResponse,
    ListModelProviderBindingsResponse,
    ListModelsResponse,
    ListProviderTypesResponse,
    ListUserProvidersResponse,
    ModelProviderBindingResponse,
    ModelProviderMappingResponse,
    ModelResponse,
    ModelSummaryResponse,
    ProviderResponse,
    ProviderSummaryResponse,
    ProviderTypeResponse,
    UnbindModelProviderRequest,
    UpdateUserModelRequest,
    UpdateUserProviderRequest,
)
from chat.container import Container
from chat.application.llm_provider_resolver import LLMProviderResolver
from chat.application.runtime_options_manifest import project_runtime_options_manifest
from chat.domain.entities.model import Model, ModelProviderMapping, ModelScope
from chat.domain.entities.provider import Provider, ProviderScope
from chat.domain.repositories import (
    ModelProviderBindingRepository,
    ModelRepository,
    ProviderRepository,
)
from chat.domain.repositories.model_provider_binding_repo import ModelInfo
from common.core.domain import R
from common.security import require_login

router = APIRouter()


def to_model_summary_response(model: Model) -> ModelSummaryResponse:
    return ModelSummaryResponse(
        id=str(model.id) if model.id else "",
        scope=model.scope,
        display_name=model.display_name,
        model_family=model.model_family,
        support_thinking=model.support_thinking,
        support_vision=model.support_vision,
        support_tools=model.support_tools,
        context_window_tokens=model.context_window_tokens,
        max_output_tokens=model.max_output_tokens,
        is_active=model.is_active,
    )


def to_model_response(model: Model) -> ModelResponse:
    return ModelResponse(
        **to_model_summary_response(model).model_dump(),
    )


def to_provider_summary_response(provider: Provider) -> ProviderSummaryResponse:
    return ProviderSummaryResponse(
        id=str(provider.id) if provider.id else "",
        name=provider.name if provider.scope != ProviderScope.SYSTEM else None,
        scope=provider.scope,
        type=provider.type,
        is_active=provider.is_active,
    )


def to_provider_response(provider: Provider) -> ProviderResponse:
    return ProviderResponse(
        **to_provider_summary_response(provider).model_dump(),
        base_url=provider.base_url,
        api_key_fingerprint=provider.api_key_fingerprint,
        input_tokens=provider.input_tokens,
        cached_input_tokens=provider.cached_input_tokens,
        output_tokens=provider.output_tokens,
        billable_tokens=provider.billable_tokens,
    )


def to_binding_response(
    model: Model,
    provider: Provider,
    mapping: ModelProviderMapping,
    llm_provider_resolver: LLMProviderResolver,
) -> ModelProviderBindingResponse:
    return ModelProviderBindingResponse(
        model=to_model_summary_response(model),
        provider=to_provider_summary_response(provider),
        mapping=to_mapping_response(mapping, provider, llm_provider_resolver),
    )


def to_mapping_response(
    mapping: ModelProviderMapping,
    provider: Provider | None,
    llm_provider_resolver: LLMProviderResolver,
) -> ModelProviderMappingResponse:
    # 系统提供者不能显示提供者名称
    return ModelProviderMappingResponse(
        model_id=str(mapping.model_id),
        provider_id=str(mapping.provider_id),
        provider_name=provider.name if provider is not None and provider.scope != ProviderScope.SYSTEM else None,
        provider_model_name=mapping.provider_model_name,
        input_billing_ratio=str(mapping.input_billing_ratio),
        cached_input_billing_ratio=str(mapping.cached_input_billing_ratio),
        output_billing_ratio=str(mapping.output_billing_ratio),
        supported_runtime_option_paths=mapping.supported_runtime_option_paths,
        support_runtime_options=(
            project_runtime_options_manifest(
                llm_provider_resolver.runtime_options_manifest(provider.type),
                mapping.supported_runtime_option_paths,
            ) if provider else {}
        ),
        is_preferred=mapping.is_preferred,
        is_active=mapping.is_active,
        priority=mapping.priority,
    )


def to_available_model_response(
    model_info: ModelInfo,
    providers: Dict[str, Provider] | None,
    llm_provider_resolver: LLMProviderResolver,
) -> AvailableModelResponse:
    return AvailableModelResponse(
        **to_model_response(model_info.model).model_dump(),
        mappings=[
            to_mapping_response(
                mapping=mapping,
                provider=providers.get(str(mapping.provider_id), None),
                llm_provider_resolver=llm_provider_resolver,
            )
            for mapping in model_info.mappings
        ],
    )


@router.get(
    "/listAvailableModels",
    response_model=R[AvailableModelsResponse],
    summary="查询可用模型",
    description="""
- 用途：查询当前用户可用于发起聊天的系统模型和个人模型。
- 请求：无业务请求参数，用户身份来自请求上下文。
- 约束：当前用户必须已登录；模型、Provider 和映射数据必须可读取。
- 处理：分别读取系统模型、用户模型及其 Provider 映射；系统模型会合并当前用户的个人 Provider 映射，只返回 active 模型，并按每条映射的 supported_runtime_option_paths 裁剪 Provider runtime options；系统 Provider 不展示 provider_name。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN。
- 响应：返回系统模型列表和用户模型列表，每个模型包含可用映射信息。
""",
)
@inject
async def list_available_models(
    user_id: str = Depends(require_login),
    model_provider_binding_repo: ModelProviderBindingRepository = Depends(
        Provide[Container.model_provider_binding_repo]
    ),
    provider_repo: ProviderRepository = Depends(Provide[Container.provider_repo]),
    llm_provider_resolver: LLMProviderResolver = Depends(Provide[Container.llm_provider_resolver]),
):
    system_model_infos = await model_provider_binding_repo.list_models_and_mappings(
        ModelScope.SYSTEM,
        user_id,
    )
    system_providers = await provider_repo.list_providers(ProviderScope.SYSTEM)
    system_providers = {
        str(provider.id): provider
        for provider in system_providers
        if provider.id is not None
    }

    user_model_infos = await model_provider_binding_repo.list_models_and_mappings(
        ModelScope.USER,
        user_id,
    )
    user_providers = await provider_repo.list_providers(ProviderScope.USER, user_id)
    user_providers = {
        str(provider.id): provider
        for provider in user_providers
        if provider.id is not None
    }

    return R.success(data=AvailableModelsResponse(
        system_models=[
            to_available_model_response(model_info, {**system_providers, **user_providers}, llm_provider_resolver)
            for model_info in system_model_infos
            if model_info.model.is_active
        ],
        user_models=[
            to_available_model_response(model_info, user_providers, llm_provider_resolver)
            for model_info in user_model_infos
            if model_info.model.is_active
        ],
    ))


@router.get(
    "/listProviderTypes",
    response_model=R[ListProviderTypesResponse],
    summary="查询可选 Provider 类型",
    description="""
- 用途：在创建 Provider 前查询后端实际支持的 Provider 类型，以及指导用户选择的名称、说明和完整运行时参数目录。
- 请求：无业务请求参数，用户身份来自请求上下文。
- 约束：当前用户必须已登录。
- 处理：根据当前注册的 LLM Provider adapter 生成类型目录；runtime_options_manifest 未按任何模型映射裁剪；supports_model_fetch 表示该类型是否实现远端模型目录拉取。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN。
- 响应：返回可选 Provider 类型列表。
""",
)
@inject
async def list_provider_types(
    _user_id: str = Depends(require_login),
    llm_provider_resolver: LLMProviderResolver = Depends(Provide[Container.llm_provider_resolver]),
):
    return R.success(data=ListProviderTypesResponse(
        provider_types=[
            ProviderTypeResponse(
                type=item.provider_type,
                display_name=item.display_name,
                desc=item.desc,
                runtime_options_manifest=item.runtime_options_manifest,
                supports_model_fetch=item.supports_model_fetch,
            )
            for item in llm_provider_resolver.provider_type_catalog()
        ],
    ))


@router.get(
    "/listUserProviders",
    response_model=R[ListUserProvidersResponse],
    summary="查询用户 Provider",
    description="""
- 用途：查询当前用户维护的个人 LLM Provider 列表。
- 请求：无业务请求参数，用户身份来自请求上下文。
- 约束：当前用户必须已登录。
- 处理：读取当前用户的 Provider 并返回脱敏后的 API Key 指纹；不返回明文 API Key。Provider 类型目录由 listProviderTypes 提供。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN。
- 响应：返回当前用户 Provider 列表。
""",
)
@inject
async def list_user_providers(
    user_id: str = Depends(require_login),
    provider_repo: ProviderRepository = Depends(Provide[Container.provider_repo]),
):
    providers = await provider_repo.list_providers(ProviderScope.USER, user_id)
    return R.success(data=ListUserProvidersResponse(
        providers=[to_provider_response(provider) for provider in providers],
    ))


@router.post(
    "/fetchProviderModels",
    response_model=R[FetchProviderModelsResponse],
    status_code=200,
    summary="拉取 Provider 模型候选",
    description="""
- 用途：从当前用户指定 Provider 的远端模型目录拉取可供导入的候选项。
- 请求：provider_id 指定用户 Provider。
- 约束：当前用户必须已登录；Provider 必须属于当前用户；Provider 类型必须支持模型目录拉取。
- 处理：只读取远端目录，不写数据库；模型配置按远端元数据、本地常见模型目录、系统默认值的顺序补全，remote_fields 和 catalog_fields 标明字段来源；已有映射会标记为已导入。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；Provider 不存在 -> ChatErrorCode.PROVIDER_NOT_FOUND；类型不支持 -> ChatErrorCode.PROVIDER_MODEL_FETCH_UNSUPPORTED；远端请求失败 -> ChatErrorCode.PROVIDER_MODEL_FETCH_FAILED。
- 响应：返回 Provider 模型候选列表。
""",
)
@inject
async def fetch_provider_models(
    req: FetchProviderModelsRequest,
    user_id: str = Depends(require_login),
    model_provider_binding_repo: ModelProviderBindingRepository = Depends(
        Provide[Container.model_provider_binding_repo]
    ),
    provider_repo: ProviderRepository = Depends(Provide[Container.provider_repo]),
    llm_provider_resolver: LLMProviderResolver = Depends(Provide[Container.llm_provider_resolver]),
):
    provider_id = PydanticObjectId(req.provider_id)
    provider = await provider_repo.get_provider(provider_id, ProviderScope.USER, user_id)
    fetched_models = await llm_provider_resolver.fetch_models(provider)
    imported_bindings = await model_provider_binding_repo.list_bindings_by_provider_id(
        provider_id,
        owner_user_id=user_id,
    )
    imported_by_name = {
        binding.mapping.provider_model_name: binding.model
        for binding in imported_bindings
    }

    return R.success(data=FetchProviderModelsResponse(
        models=[
            FetchedProviderModel(
                **fetched_model.metadata.model_dump(),
                provider_model_name=fetched_model.provider_model_name,
                remote_fields=list(fetched_model.remote_fields),
                catalog_fields=list(fetched_model.catalog_fields),
                already_imported=(
                    fetched_model.provider_model_name in imported_by_name
                ),
                imported_model_id=(
                    str(imported_by_name[fetched_model.provider_model_name].id)
                    if fetched_model.provider_model_name in imported_by_name else None
                ),
            )
            for fetched_model in fetched_models
        ],
    ))


@router.post(
    "/importProviderModels",
    response_model=R[ImportProviderModelsResponse],
    status_code=200,
    summary="批量导入 Provider 模型",
    description="""
- 用途：将前端选中的远端模型批量导入为当前用户模型并绑定指定 Provider。
- 请求：provider_id 指定用户 Provider；models 包含远端模型名、展示名及前端确认后的模型配置字段。
- 约束：当前用户必须已登录；Provider 必须属于当前用户；同一请求中的远端模型名不能重复。
- 处理：使用前端确认的模型配置批量创建 Model 与 Mapping，失败时回滚本批已创建数据；已有相同 provider_id + provider_model_name 的项幂等跳过；不覆盖、停用或删除已有模型。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；Provider 不存在 -> ChatErrorCode.PROVIDER_NOT_FOUND；展示名冲突 -> ChatErrorCode.MODEL_ALREADY_EXISTS；请求参数校验失败 -> ResultCode.PARAM_ERROR。
- 响应：返回创建数、跳过数及新建模型摘要。
""",
)
@inject
async def import_provider_models(
    req: ImportProviderModelsRequest,
    user_id: str = Depends(require_login),
    model_provider_binding_repo: ModelProviderBindingRepository = Depends(
        Provide[Container.model_provider_binding_repo]
    ),
    provider_repo: ProviderRepository = Depends(Provide[Container.provider_repo]),
):
    provider_id = PydanticObjectId(req.provider_id)
    await provider_repo.get_provider(provider_id, ProviderScope.USER, user_id)
    imported_models, skipped_count = await model_provider_binding_repo.import_provider_models(
        provider_id=provider_id,
        models=[
            (
                item.provider_model_name,
                Model(
                    display_name=item.display_name,
                    model_family=item.model_family,
                    support_thinking=item.support_thinking,
                    support_vision=item.support_vision,
                    support_tools=item.support_tools,
                    context_window_tokens=item.context_window_tokens,
                    max_output_tokens=item.max_output_tokens,
                ),
            )
            for item in req.models
        ],
        owner_user_id=user_id,
    )
    return R.success(data=ImportProviderModelsResponse(
        created_count=len(imported_models),
        skipped_count=skipped_count,
        models=[
            ImportedProviderModelResponse(
                id=str(model.id),
                display_name=model.display_name,
            )
            for model in imported_models
        ],
    ))


@router.post(
    "/createUserProvider",
    response_model=R,
    status_code=200,
    summary="创建用户 Provider",
    description="""
- 用途：为当前用户新增一个个人 LLM Provider。
- 请求：name、type、api_key 描述 Provider；base_url 可选指定自定义网关；is_active 控制是否启用。
- 约束：当前用户必须已登录；同一用户下 Provider 名称不能重复；请求参数必须满足 schema 约束。
- 处理：创建归属于当前用户的 Provider，保存 API Key 并生成指纹；不自动绑定模型。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；Provider 已存在 -> ChatErrorCode.PROVIDER_ALREADY_EXISTS；请求参数校验失败 -> ResultCode.PARAM_ERROR。
- 响应：成功时返回空结果。
""",
)
@inject
async def create_user_provider(
    req: CreateUserProviderRequest,
    user_id: str = Depends(require_login),
    provider_repo: ProviderRepository = Depends(Provide[Container.provider_repo]),
):
    await provider_repo.create_provider(
        Provider(
            name=req.name,
            base_url=req.base_url,
            api_key=req.api_key,
            type=req.type,
            is_active=req.is_active,
        ),
        scope=ProviderScope.USER,
        owner_user_id=user_id
    )
    return R.success()


@router.post(
    "/updateUserProvider",
    response_model=R,
    status_code=200,
    summary="更新用户 Provider",
    description="""
- 用途：维护当前用户的个人 LLM Provider 配置。
- 请求：provider_id 指定目标 Provider；name、base_url、api_key、type、is_active 未传时不更新对应字段。
- 约束：当前用户必须已登录；目标 Provider 必须属于当前用户；更新后的 Provider 名称不能与同用户其他 Provider 冲突。
- 处理：按传入字段更新 Provider；不直接修改模型或模型映射。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；Provider 不存在或不属于当前用户 -> ChatErrorCode.PROVIDER_NOT_FOUND；Provider 名称冲突 -> ChatErrorCode.PROVIDER_ALREADY_EXISTS；请求参数校验失败 -> ResultCode.PARAM_ERROR。
- 响应：成功时返回空结果。
""",
)
@inject
async def update_user_provider(
    req: UpdateUserProviderRequest,
    user_id: str = Depends(require_login),
    provider_repo: ProviderRepository = Depends(Provide[Container.provider_repo]),
):
    provider_id = PydanticObjectId(req.provider_id)
    updates = req.model_dump(exclude={"provider_id"}, exclude_unset=True)
    await provider_repo.update_provider(provider_id, updates, ProviderScope.USER, user_id)
    return R.success()


@router.post(
    "/deleteUserProvider",
    response_model=R,
    status_code=200,
    summary="删除用户 Provider",
    description="""
- 用途：删除当前用户的个人 LLM Provider。
- 请求：provider_id 指定目标 Provider。
- 约束：当前用户必须已登录；目标 Provider 必须属于当前用户。
- 处理：删除 Provider 记录；关联映射的约束由 repository 保证。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；Provider 不存在或不属于当前用户 -> ChatErrorCode.PROVIDER_NOT_FOUND；Provider 仍被模型映射使用 -> ChatErrorCode.PROVIDER_IN_USE；请求参数校验失败 -> ResultCode.PARAM_ERROR。
- 响应：成功时返回空结果。
""",
)
@inject
async def delete_user_provider(
    req: DeleteUserProviderRequest,
    user_id: str = Depends(require_login),
    provider_repo: ProviderRepository = Depends(Provide[Container.provider_repo]),
):
    provider_id = PydanticObjectId(req.provider_id)
    await provider_repo.remove_provider(provider_id, ProviderScope.USER, user_id)
    return R.success()


@router.get(
    "/listModelsByProviderId",
    response_model=R[ListModelProviderBindingsResponse],
    summary="按 Provider 查询模型绑定",
    description="""
- 用途：查询当前用户指定 Provider 下关联的系统模型或个人模型及绑定配置。
- 请求：provider_id 指定当前用户的个人 Provider。
- 约束：当前用户必须已登录；Provider 必须属于当前用户。
- 处理：按 Provider ID 查询模型映射，以统一 Binding 结构返回模型、Provider 摘要和映射配置。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；Provider 不存在或不属于当前用户 -> ChatErrorCode.PROVIDER_NOT_FOUND；请求参数校验失败 -> ResultCode.PARAM_ERROR。
- 响应：返回模型与 Provider 的 Binding 列表。
""",
)
@inject
async def list_models_by_provider_id(
    provider_id: str = Query(..., description="Provider ID"),
    user_id: str = Depends(require_login),
    model_provider_binding_repo: ModelProviderBindingRepository = Depends(
        Provide[Container.model_provider_binding_repo]
    ),
    llm_provider_resolver: LLMProviderResolver = Depends(Provide[Container.llm_provider_resolver]),
):
    bindings = await model_provider_binding_repo.list_bindings_by_provider_id(
        PydanticObjectId(provider_id),
        owner_user_id=user_id,
    )
    return R.success(data=ListModelProviderBindingsResponse(
        bindings=[
            to_binding_response(
                model=binding.model,
                provider=binding.provider,
                mapping=binding.mapping,
                llm_provider_resolver=llm_provider_resolver,
            )
            for binding in bindings
        ],
    ))


@router.get(
    "/listProvidersByModelId",
    response_model=R[ListModelProviderBindingsResponse],
    summary="按模型查询 Provider 绑定",
    description="""
- 用途：查询指定系统模型或当前用户个人模型关联的 Provider 及绑定配置。
- 请求：model_id 指定系统模型或当前用户的个人模型。
- 约束：当前用户必须已登录；模型必须是系统模型或属于当前用户。
- 处理：按 Model ID 查询当前用户可见映射，以与 listModelsByProviderId 相同的 Binding 结构返回模型、Provider 摘要和映射配置；系统 Provider 不展示名称。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；模型不存在或不可访问 -> ChatErrorCode.MODEL_NOT_FOUND；请求参数校验失败 -> ResultCode.PARAM_ERROR。
- 响应：返回模型与 Provider 的 Binding 列表。
""",
)
@inject
async def list_providers_by_model_id(
    model_id: str = Query(..., description="Model ID"),
    user_id: str = Depends(require_login),
    model_provider_binding_repo: ModelProviderBindingRepository = Depends(
        Provide[Container.model_provider_binding_repo]
    ),
    llm_provider_resolver: LLMProviderResolver = Depends(Provide[Container.llm_provider_resolver]),
):
    bindings = await model_provider_binding_repo.list_bindings_by_model_id(
        PydanticObjectId(model_id),
        user_id,
    )
    return R.success(data=ListModelProviderBindingsResponse(
        bindings=[
            to_binding_response(
                model=binding.model,
                provider=binding.provider,
                mapping=binding.mapping,
                llm_provider_resolver=llm_provider_resolver,
            )
            for binding in bindings
        ],
    ))


@router.get(
    "/listModels",
    response_model=R[ListModelsResponse],
    summary="查询模型",
    description="""
- 用途：查询当前用户的全部个人模型和系统模型。
- 请求：无业务请求参数，用户身份来自请求上下文。
- 约束：当前用户必须已登录。
- 处理：按作用域读取系统模型或当前用户的个人模型；不聚合 Provider 映射。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN。
- 响应：返回当前用户模型列表。
""",
)
@inject
async def list_models(
    model_scope: ModelScope,
    user_id: str = Depends(require_login),
    model_repo: ModelRepository = Depends(Provide[Container.model_repo]),
):
    models = await model_repo.list_models(model_scope, user_id)
    return R.success(data=ListModelsResponse(
        models=[to_model_response(model) for model in models],
    ))


@router.post(
    "/createUserModel",
    response_model=R,
    status_code=200,
    summary="创建用户模型",
    description="""
- 用途：为当前用户新增一个个人模型定义。
- 请求：display_name、model_family、能力开关和上下文窗口字段描述模型能力。
- 约束：当前用户必须已登录；同一用户下模型展示名不能重复；请求参数必须满足 schema 约束。
- 处理：创建归属于当前用户的模型定义；不自动创建 Provider 或模型映射。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；模型已存在 -> ChatErrorCode.MODEL_ALREADY_EXISTS；请求参数校验失败 -> ResultCode.PARAM_ERROR。
- 响应：成功时返回空结果。
""",
)
@inject
async def create_user_model(
    req: CreateUserModelRequest,
    user_id: str = Depends(require_login),
    model_repo: ModelRepository = Depends(Provide[Container.model_repo]),
):
    await model_repo.create_model(
        Model(
            display_name=req.display_name,
            model_family=req.model_family,
            support_thinking=req.support_thinking,
            support_vision=req.support_vision,
            support_tools=req.support_tools,
            context_window_tokens=req.context_window_tokens,
            max_output_tokens=req.max_output_tokens,
        ),
        scope=ModelScope.USER,
        owner_user_id=user_id
    )
    return R.success()


@router.post(
    "/updateUserModel",
    response_model=R,
    status_code=200,
    summary="更新用户模型",
    description="""
- 用途：维护当前用户的个人模型定义。
- 请求：model_id 指定目标模型；display_name、model_family、能力开关、上下文窗口和 is_active 未传时不更新对应字段。
- 约束：当前用户必须已登录；目标模型必须属于当前用户；更新后的模型展示名不能与同用户其他模型冲突。
- 处理：按传入字段更新模型定义；不直接修改 Provider 或模型映射。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；模型不存在或不属于当前用户 -> ChatErrorCode.MODEL_NOT_FOUND；模型展示名冲突 -> ChatErrorCode.MODEL_ALREADY_EXISTS；请求参数校验失败 -> ResultCode.PARAM_ERROR。
- 响应：成功时返回空结果。
""",
)
@inject
async def update_user_model(
    req: UpdateUserModelRequest,
    user_id: str = Depends(require_login),
    model_repo: ModelRepository = Depends(Provide[Container.model_repo]),
):
    model_id = PydanticObjectId(req.model_id)
    updates = req.model_dump(exclude={"model_id"}, exclude_unset=True)
    await model_repo.update_model(model_id, updates, ModelScope.USER, user_id)
    return R.success()


@router.post(
    "/deleteUserModel",
    response_model=R,
    status_code=200,
    summary="删除用户模型",
    description="""
- 用途：删除当前用户的个人模型定义。
- 请求：model_id 指定目标模型。
- 约束：当前用户必须已登录；目标模型必须属于当前用户。
- 处理：删除模型定义；关联映射的清理由 repository 保证。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；模型不存在或不属于当前用户 -> ChatErrorCode.MODEL_NOT_FOUND；请求参数校验失败 -> ResultCode.PARAM_ERROR。
- 响应：成功时返回空结果。
""",
)
@inject
async def delete_user_model(
    req: DeleteUserModelRequest,
    user_id: str = Depends(require_login),
    model_repo: ModelRepository = Depends(Provide[Container.model_repo]),
):
    model_id = PydanticObjectId(req.model_id)
    await model_repo.delete_model(model_id, ModelScope.USER, user_id)
    return R.success()


@router.post(
    "/bindModelProvider",
    response_model=R,
    status_code=200,
    summary="绑定模型 Provider",
    description="""
- 用途：为当前用户可访问的模型绑定一个个人 Provider 侧模型名称。
- 请求：model_id 指定系统模型或用户模型；provider_id 指定用户 Provider；provider_model_name 是 Provider 实际模型名；三档 billing ratio 描述输入、缓存输入、输出的计费倍率；supported_runtime_option_paths 可选声明该 Provider 模型支持的运行时参数 JSON Pointer 白名单，null 表示全部、空数组表示全部禁用；is_preferred 和 is_active 控制映射偏好与启用状态。
- 约束：当前用户必须已登录；模型必须是系统模型或当前用户模型；Provider 必须属于当前用户。
- 处理：创建或更新模型到 Provider 的映射关系；设置 Provider 侧模型名、运行时参数白名单、启用状态和首选状态；不修改模型定义或 Provider 凭证。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；模型不存在或不可访问 -> ChatErrorCode.MODEL_NOT_FOUND；Provider 不存在或不属于当前用户 -> ChatErrorCode.PROVIDER_NOT_FOUND；并发创建映射冲突 -> ChatErrorCode.MODEL_MAPPING_ALREADY_EXISTS；请求参数校验失败 -> ResultCode.PARAM_ERROR。
- 响应：成功时返回空结果。
""",
)
@inject
async def bind_model_provider(
    req: BindModelProviderRequest,
    user_id: str = Depends(require_login),
    model_provider_binding_repo: ModelProviderBindingRepository = Depends(
        Provide[Container.model_provider_binding_repo]
    ),
):
    await model_provider_binding_repo.bind_model_to_provider(
        PydanticObjectId(req.model_id),
        PydanticObjectId(req.provider_id),
        req.provider_model_name,
        only_system_model=False,
        owner_user_id=user_id,
        input_billing_ratio=Decimal(req.input_billing_ratio),
        cached_input_billing_ratio=Decimal(req.cached_input_billing_ratio),
        output_billing_ratio=Decimal(req.output_billing_ratio),
        supported_runtime_option_paths=req.supported_runtime_option_paths,
        is_preferred=req.is_preferred,
        is_active=req.is_active,
    )
    return R.success()


@router.post(
    "/unbindModelProvider",
    response_model=R,
    status_code=200,
    summary="解绑模型 Provider",
    description="""
- 用途：解除当前用户可访问模型与个人 Provider 的绑定关系。
- 请求：model_id 指定系统模型或用户模型；provider_id 指定用户 Provider。
- 约束：当前用户必须已登录；目标映射必须存在且属于当前用户。
- 处理：删除模型到 Provider 的映射关系；不删除模型定义或 Provider。
- 失败：未登录 -> PermissionErrorCode.NOT_LOGIN；模型不存在或不可访问 -> ChatErrorCode.MODEL_NOT_FOUND；模型供应商映射不存在 -> ChatErrorCode.MODEL_MAPPING_NOT_FOUND；请求参数校验失败 -> ResultCode.PARAM_ERROR。
- 响应：成功时返回空结果。
""",
)
@inject
async def unbind_model_provider(
    req: UnbindModelProviderRequest,
    user_id: str = Depends(require_login),
    model_provider_binding_repo: ModelProviderBindingRepository = Depends(
        Provide[Container.model_provider_binding_repo]
    ),
):
    await model_provider_binding_repo.unbind_model_from_provider(
        PydanticObjectId(req.model_id),
        PydanticObjectId(req.provider_id),
        only_system_model=False,
        owner_user_id=user_id
    )
    return R.success()
