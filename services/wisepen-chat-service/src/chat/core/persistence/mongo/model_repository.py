from datetime import datetime, timezone
from typing import Any, List, Optional

from beanie import PydanticObjectId
from pymongo.errors import DuplicateKeyError

from chat.domain.entities.model import Model, ModelProviderMapping, ModelScope
from chat.domain.error_codes import ChatErrorCode
from chat.domain.repositories.model_repo import ModelRepository
from common.core.exceptions import ServiceException


class MongoModelRepository(ModelRepository):
    """Model 的 MongoDB 仓储实现。"""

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

    async def get_accessible_model(
        self,
        model_id: PydanticObjectId,
        owner_user_id: str,
        active_only: bool = False,
    ) -> Model:
        model = await self._find_accessible_model(model_id, owner_user_id, active_only)
        if model is None:
            raise ServiceException(ChatErrorCode.MODEL_NOT_FOUND)
        return model

    async def list_models(
        self,
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> List[Model]:
        if scope == ModelScope.SYSTEM:
            return await Model.find(
                Model.scope == ModelScope.SYSTEM
            ).sort("-is_active", "-updated_at").to_list()
        return await Model.find(
            Model.scope == ModelScope.USER,
            Model.owner_user_id == owner_user_id,
        ).sort("-is_active", "-updated_at").to_list()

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
