from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, List, Optional

from beanie import PydanticObjectId
from beanie.odm.operators.find.logical import Or, And
from pymongo.errors import DuplicateKeyError

from chat.domain.entities.model import Model, ModelProviderMapping, ModelScope
from chat.domain.entities.provider import Provider, ProviderScope, ProviderType
from chat.domain.error_codes import ChatErrorCode
from chat.domain.repositories.model_repo import ModelInfo, ModelRepository, ModelRequestInfo
from common.core.exceptions import ServiceException
from common.logger import error


class MongoModelRepository(ModelRepository):
    """Model / ModelProviderMapping / Provider 的 MongoDB 仓储实现
    scope 显式区分 SYSTEM 与 USER，USER 作用域下由 owner_user_id 指定归属用户
    """

    async def get_model(
        self,
        model_id: PydanticObjectId,
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> Model:
        model = await Model.find_one(
            Model.id == model_id,
            Model.scope == scope,
            Model.owner_user_id == owner_user_id,
        )
        if model is None:
            raise ServiceException(ChatErrorCode.MODEL_NOT_FOUND)

        return model

    async def list_models_and_mappings(
        self,
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> List[ModelInfo]:
        if scope == ModelScope.SYSTEM:
            models = await Model.find(
                Model.scope == ModelScope.SYSTEM
            ).sort("-is_active", "-updated_at").to_list()
        else:
            models = await Model.find(
                Model.scope == ModelScope.USER,
                Model.owner_user_id == owner_user_id
            ).sort("-is_active", "-updated_at").to_list()

        return [
            ModelInfo(
                model=model,
                mappings=await self._list_mappings_for_model(model, owner_user_id),
            )
            for model in models
        ]

    async def _list_mappings_for_model(
        self,
        model: Model,
        user_id: Optional[str],
    ) -> List[ModelProviderMapping]:
        return await ModelProviderMapping.find(
            {
                "model_id": model.id,
                "owner_user_id": {"$in": [user_id, None]},
            }
        ).sort("-is_active", "-is_preferred", "+priority", "+created_at").to_list()

    async def list_models_by_provider_id(
        self,
        provider_id: PydanticObjectId,
        only_system_model: Optional[bool] = False,
        owner_user_id: Optional[str] = None,
    ) -> List[ModelInfo]:
        mappings = await ModelProviderMapping.find(
            ModelProviderMapping.provider_id == provider_id,
            ModelProviderMapping.owner_user_id == owner_user_id,
        ).sort("-is_active", "-is_preferred", "+priority", "+created_at").to_list()

        result: List[ModelInfo] = []
        for mapping in mappings:
            if only_system_model:
                model = await Model.find_one(Model.id == mapping.model_id, Model.scope == ModelScope.SYSTEM)
            else:
                model = await self._find_accessible_model(mapping.model_id, owner_user_id)
            if model is not None:
                result.append(ModelInfo(model=model, mappings=[mapping]))

        return result

    async def create_model(
        self,
        model: Model,
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> Model:
        now = datetime.now(timezone.utc)

        model.scope = scope
        model.owner_user_id = owner_user_id if scope is ModelScope.USER else None
        model.is_active = True
        model.created_at = model.created_at or now
        model.updated_at = now

        try:
            await model.insert()
        except DuplicateKeyError:
            raise ServiceException(ChatErrorCode.MODEL_ALREADY_EXISTS)

        return model

    async def import_provider_models(
        self,
        provider_id: PydanticObjectId,
        models: List[tuple[str, Model]],
        owner_user_id: str,
    ) -> tuple[List[Model], int]:
        """批量创建用户模型及其 Provider 映射，并返回创建项与幂等跳过数"""
        # 导入只允许绑定当前用户自己的 Provider
        provider = await Provider.find_one(
            Provider.id == provider_id,
            Provider.scope == ProviderScope.USER,
            Provider.owner_user_id == owner_user_id,
        )
        if provider is None:
            raise ServiceException(ChatErrorCode.PROVIDER_NOT_FOUND)

        # 已存在相同 Provider 侧模型名的映射视为已导入
        # 重复请求直接跳过
        existing_mappings = await ModelProviderMapping.find(
            ModelProviderMapping.provider_id == provider_id,
            ModelProviderMapping.owner_user_id == owner_user_id,
        ).to_list()
        existing_provider_model_names = {
            mapping.provider_model_name
            for mapping in existing_mappings
        }
        pending_models = [
            item
            for item in models
            if item[0] not in existing_provider_model_names
        ]
        skipped_count = len(models) - len(pending_models)
        if not pending_models:
            return [], skipped_count

        # 写入前一次性检查展示名
        # 避免批处理中途才发现唯一键冲突
        display_names = [model.display_name for _, model in pending_models]
        if len(display_names) != len(set(display_names)):
            raise ServiceException(ChatErrorCode.MODEL_ALREADY_EXISTS)
        conflicting_model = await Model.find_one({
            "scope": ModelScope.USER.value,
            "owner_user_id": owner_user_id,
            "display_name": {"$in": display_names},
        })
        if conflicting_model is not None:
            raise ServiceException(ChatErrorCode.MODEL_ALREADY_EXISTS)

        # 每个候选需要同时创建 Model 和 Mapping，任一步失败都回滚本批新建模型
        created_models: List[Model] = []
        try:
            for provider_model_name, model in pending_models:
                created_model = await self.create_model(
                    model,
                    ModelScope.USER,
                    owner_user_id,
                )
                created_models.append(created_model)
                await self.bind_model_to_provider(
                    created_model.id,
                    provider_id,
                    provider_model_name,
                    owner_user_id=owner_user_id,
                )
        except Exception:
            # 失败时补偿删除本批新建数据
            for created_model in reversed(created_models):
                try:
                    await self.delete_model(
                        created_model.id,
                        ModelScope.USER,
                        owner_user_id,
                    )
                except Exception as cleanup_exc:
                    error(
                        "imported provider model rollback failed.",
                        model_id=str(created_model.id),
                        provider_id=str(provider_id),
                        exc=cleanup_exc,
                    )
            raise

        return created_models, skipped_count

    async def update_model(
        self,
        model_id: PydanticObjectId,
        updates: dict[str, Any],
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> Model:
        model = await self.get_model(model_id, scope, owner_user_id)

        if "display_name" in updates:
            model.display_name = updates["display_name"]
        if "model_family" in updates:
            model.model_family = updates["model_family"]
        if "runtime_options" in updates:
            model.runtime_options = updates["runtime_options"]
        if "support_thinking" in updates:
            model.support_thinking = updates["support_thinking"]
        if "support_vision" in updates:
            model.support_vision = updates["support_vision"]
        if "support_tools" in updates:
            model.support_tools = updates["support_tools"]
        if "context_window_tokens" in updates:
            model.context_window_tokens = updates["context_window_tokens"]
        if "max_output_tokens" in updates:
            model.max_output_tokens = updates["max_output_tokens"]
        if "is_active" in updates:
            model.is_active = updates["is_active"]

        model.updated_at = datetime.now(timezone.utc)

        try:
            await model.save()
        except DuplicateKeyError:
            raise ServiceException(ChatErrorCode.MODEL_ALREADY_EXISTS)

        return model

    async def delete_model(
        self,
        model_id: PydanticObjectId,
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> None:
        model = await self.get_model(model_id, scope, owner_user_id)

        # SYSTEM 模型可能同时被系统映射和多个用户的覆盖映射引用，级联删除全部映射
        # USER 模型只可能被其所有者引用
        mapping_filters = [ModelProviderMapping.model_id == model_id]
        if scope is ModelScope.USER:
            mapping_filters.append(ModelProviderMapping.owner_user_id == owner_user_id)

        mappings = await ModelProviderMapping.find(*mapping_filters).to_list()

        for mapping in mappings:
            await mapping.delete()

        await model.delete()

    async def bind_model_to_provider(
        self,
        model_id: PydanticObjectId,
        provider_id: PydanticObjectId,
        provider_model_name: str,
        only_system_model: Optional[bool] = False,
        owner_user_id: Optional[str] = None,
        input_billing_ratio: Decimal = Decimal("1"),
        cached_input_billing_ratio: Decimal = Decimal("1"),
        output_billing_ratio: Decimal = Decimal("1"),
        supported_runtime_option_paths: Optional[List[str]] = None,
        is_preferred: bool = True,
        is_active: bool = True,
    ) -> ModelProviderMapping:
        if only_system_model:
            model = await Model.find_one(Model.id == model_id, Model.scope == ModelScope.SYSTEM)
        else:
            model = await self._find_accessible_model(model_id, owner_user_id)
        if model is None: raise ServiceException(ChatErrorCode.MODEL_NOT_FOUND)

        provider = await Provider.find_one(
            Provider.id == provider_id,
            Provider.owner_user_id == owner_user_id,
        )
        if provider is None: raise ServiceException(ChatErrorCode.PROVIDER_NOT_FOUND)

        mapping = await ModelProviderMapping.find_one(
            ModelProviderMapping.model_id == model_id,
            ModelProviderMapping.provider_id == provider_id,
            ModelProviderMapping.owner_user_id == owner_user_id,
        )

        now = datetime.now(timezone.utc)
        is_preferred = False if not is_active else is_preferred

        if mapping is None:
            mapping = ModelProviderMapping(
                model_id=model_id,
                provider_id=provider_id,
                provider_model_name=provider_model_name,
                input_billing_ratio=input_billing_ratio,
                cached_input_billing_ratio=cached_input_billing_ratio,
                output_billing_ratio=output_billing_ratio,
                supported_runtime_option_paths=supported_runtime_option_paths,
                owner_user_id=owner_user_id,
                is_preferred=is_preferred,
                is_active=is_active,
                priority=0,
                created_at=now,
                updated_at=now,
            )

            try:
                if is_preferred: # 如果设为首选
                    await self._clear_preferred_mappings(model_id, owner_user_id, now) # 移除其他首选项
                await mapping.insert()
            except DuplicateKeyError:
                raise ServiceException(ChatErrorCode.MODEL_MAPPING_ALREADY_EXISTS)

            return mapping

        mapping.provider_model_name = provider_model_name
        mapping.input_billing_ratio = input_billing_ratio
        mapping.cached_input_billing_ratio = cached_input_billing_ratio
        mapping.output_billing_ratio = output_billing_ratio
        mapping.supported_runtime_option_paths = supported_runtime_option_paths
        mapping.updated_at = now

        try:
            if is_preferred == True and mapping.is_preferred == False: # 如果设为首选且此前不是首选
                await self._clear_preferred_mappings(model_id, owner_user_id, now) # 移除其他首选项

            mapping.is_preferred = is_preferred
            mapping.is_active = is_active
            await mapping.save()
        except DuplicateKeyError:
            raise ServiceException(ChatErrorCode.MODEL_MAPPING_ALREADY_EXISTS)

        return mapping

    async def _clear_preferred_mappings(
        self,
        model_id: PydanticObjectId,
        owner_user_id: Optional[str],
        now: datetime,
    ) -> None:
        mappings = await ModelProviderMapping.find(
            ModelProviderMapping.model_id == model_id,
            ModelProviderMapping.owner_user_id == owner_user_id,
            ModelProviderMapping.is_preferred == True,
        ).to_list()

        for mapping in mappings:
            mapping.is_preferred = False
            mapping.updated_at = now
            await mapping.save()

    async def unbind_model_from_provider(
        self,
        model_id: PydanticObjectId,
        provider_id: PydanticObjectId,
        only_system_model: Optional[bool] = False,
        owner_user_id: Optional[str] = None,
    ) -> None:
        if only_system_model:
            model = await Model.find_one(Model.id == model_id, Model.scope == ModelScope.SYSTEM)
        else:
            model = await self._find_accessible_model(model_id, owner_user_id)
        if model is None: raise ServiceException(ChatErrorCode.MODEL_NOT_FOUND)

        mapping = await ModelProviderMapping.find_one(
            ModelProviderMapping.model_id == model_id,
            ModelProviderMapping.provider_id == provider_id,
            ModelProviderMapping.owner_user_id == owner_user_id,
        )
        if mapping is None:
            raise ServiceException(ChatErrorCode.MODEL_MAPPING_NOT_FOUND)

        was_preferred = mapping.is_preferred
        await mapping.delete()

        if was_preferred:
            await self._promote_next_preferred_mapping(model_id, owner_user_id)

    async def _promote_next_preferred_mapping(
        self,
        model_id: PydanticObjectId,
        owner_user_id: Optional[str],
    ) -> None:
        mappings = await ModelProviderMapping.find(
            ModelProviderMapping.model_id == model_id,
            ModelProviderMapping.owner_user_id == owner_user_id,
            ModelProviderMapping.is_active == True,
        ).sort("+priority", "+created_at").limit(1).to_list()

        if not mappings:
            return

        mapping = mappings[0]
        mapping.is_preferred = True
        mapping.updated_at = datetime.now(timezone.utc)
        await mapping.save()

    async def resolve_model_for_chat(
        self,
        model_id: PydanticObjectId,
        user_id: str,
        provider_id: Optional[PydanticObjectId] = None,
        runtime_options: Optional[dict[str, Any]] = None
    ) -> ModelRequestInfo:
        runtime_options = runtime_options or {}
        model = await self._find_accessible_model(model_id, user_id, active_only=True)
        if model is None:
            raise ServiceException(ChatErrorCode.MODEL_NOT_FOUND)

        mapping: ModelProviderMapping | None = None
        if provider_id is not None:
            mapping = await ModelProviderMapping.find_one(
                ModelProviderMapping.model_id == model.id,
                ModelProviderMapping.provider_id == provider_id,
                ModelProviderMapping.is_active == True,
            ) # 检索指定的 provider-model 映射
            if mapping is None: # 未找到 provider_id 对应的提供者，报错
                raise ServiceException(ChatErrorCode.MODEL_MAPPING_NOT_FOUND)
            if mapping.owner_user_id is not None and mapping.owner_user_id != user_id: # 不是系统提供者也不是该用户的提供者
                raise ServiceException(ChatErrorCode.MODEL_MAPPING_NOT_FOUND)
        else:
            mappings = await ModelProviderMapping.find(
                ModelProviderMapping.model_id == model.id,
                ModelProviderMapping.owner_user_id == user_id,
                ModelProviderMapping.is_active == True,
            ).sort("-is_preferred", "+priority", "+created_at").limit(1).to_list() # 检索该用户最优先的可用 provider-model 映射
            if mappings: mapping = mappings[0]
            else:# 未能找到
                # 模型是用户自定义模型，不可能有系统提供者，报错
                if model.scope is not ModelScope.SYSTEM: raise ServiceException(ChatErrorCode.MODEL_MAPPING_NOT_FOUND)
                else: # 降级尝试使用系统提供者
                    mappings = await ModelProviderMapping.find(
                        ModelProviderMapping.model_id == model.id,
                        ModelProviderMapping.owner_user_id == None, # 系统映射没有 owner_user_id
                        ModelProviderMapping.is_active == True,
                    ).sort("-is_preferred", "+priority", "+created_at").limit(1).to_list()
                    # 仍然没有，报错
                    if mappings: mapping = mappings[0]
                    else: raise ServiceException(ChatErrorCode.MODEL_MAPPING_NOT_FOUND)

        provider = await Provider.find_one(
            Provider.id == mapping.provider_id,
            Provider.owner_user_id == mapping.owner_user_id,
            Provider.is_active == True,
        )
        if provider is None: raise ServiceException(ChatErrorCode.PROVIDER_NOT_FOUND)

        return ModelRequestInfo(model=model, mapping=mapping, provider=provider, runtime_options=runtime_options)

    async def _find_accessible_model(
        self,
        model_id: PydanticObjectId,
        user_id: str,
        active_only: bool = False,
    ) -> Optional[Model]:
        user_filters = [
            Model.id == model_id,
            Model.scope == ModelScope.USER,
            Model.owner_user_id == user_id,
        ]
        if active_only: user_filters.append(Model.is_active == True)
        user_model = await Model.find_one(*user_filters)
        if user_model is not None:
            return user_model

        system_filters = [
            Model.id == model_id,
            Model.scope == ModelScope.SYSTEM
        ]
        if active_only: system_filters.append(Model.is_active == True)
        return await Model.find_one(*system_filters)
