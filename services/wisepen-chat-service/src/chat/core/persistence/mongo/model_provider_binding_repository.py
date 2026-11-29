from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, List, Optional

from beanie import PydanticObjectId
from pymongo.errors import DuplicateKeyError

from chat.domain.entities.model import Model, ModelProviderMapping, ModelScope
from chat.domain.entities.provider import Provider, ProviderScope
from chat.domain.error_codes import ChatErrorCode
from chat.domain.repositories.model_provider_binding_repo import (
    ModelInfo,
    ModelProviderBindingInfo,
    ModelProviderBindingRepository,
    ModelRequestInfo,
)
from chat.domain.repositories.model_repo import ModelRepository
from common.core.exceptions import ServiceException
from common.logger import error


class MongoModelProviderBindingRepository(ModelProviderBindingRepository):
    """Model 与 Provider 绑定关系的 MongoDB 仓储实现"""

    def __init__(self, model_repo: ModelRepository) -> None:
        self._model_repo = model_repo

    async def list_models_and_mappings(
        self,
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> List[ModelInfo]:
        models = await self._model_repo.list_models(scope, owner_user_id)
        return [
            ModelInfo(
                model=model,
                mappings=await self._list_mappings_for_model(model.id, owner_user_id),
            )
            for model in models
        ]

    async def list_bindings_by_provider_id(
        self,
        provider_id: PydanticObjectId,
        only_system_model: bool = False,
        owner_user_id: Optional[str] = None,
    ) -> List[ModelProviderBindingInfo]:
        provider_scope = ProviderScope.SYSTEM if only_system_model else ProviderScope.USER
        provider = await Provider.find_one(
            Provider.id == provider_id,
            Provider.scope == provider_scope,
            Provider.owner_user_id == owner_user_id,
        )
        if provider is None:
            raise ServiceException(ChatErrorCode.PROVIDER_NOT_FOUND)

        mappings = await ModelProviderMapping.find(
            ModelProviderMapping.provider_id == provider_id,
            ModelProviderMapping.owner_user_id == owner_user_id,
        ).sort("-is_active", "-is_preferred", "+priority", "+created_at").to_list()

        bindings: List[ModelProviderBindingInfo] = []
        for mapping in mappings:
            if only_system_model:
                model = await self._model_repo.get_model(
                    mapping.model_id,
                    ModelScope.SYSTEM,
                )
            else:
                model = await self._model_repo.get_accessible_model(
                    mapping.model_id,
                    owner_user_id,
                )
            bindings.append(
                ModelProviderBindingInfo(
                    model=model,
                    provider=provider,
                    mapping=mapping,
                )
            )
        return bindings

    async def list_bindings_by_model_id(
        self,
        model_id: PydanticObjectId,
        owner_user_id: str,
    ) -> List[ModelProviderBindingInfo]:
        model = await self._model_repo.get_accessible_model(model_id, owner_user_id)
        mappings = await self._list_mappings_for_model(model.id, owner_user_id)
        bindings: List[ModelProviderBindingInfo] = []
        for mapping in mappings:
            provider = await Provider.find_one(
                Provider.id == mapping.provider_id,
                Provider.owner_user_id == mapping.owner_user_id,
            )
            if provider is None:
                raise ServiceException(ChatErrorCode.PROVIDER_NOT_FOUND)
            bindings.append(
                ModelProviderBindingInfo(
                    model=model,
                    provider=provider,
                    mapping=mapping,
                )
            )
        return bindings

    async def import_provider_models(
        self,
        provider_id: PydanticObjectId,
        models: List[tuple[str, Model]],
        owner_user_id: str,
    ) -> tuple[List[Model], int]:
        provider = await Provider.find_one(
            Provider.id == provider_id,
            Provider.scope == ProviderScope.USER,
            Provider.owner_user_id == owner_user_id,
        )
        if provider is None:
            raise ServiceException(ChatErrorCode.PROVIDER_NOT_FOUND)

        existing_mappings = await ModelProviderMapping.find(
            ModelProviderMapping.provider_id == provider_id,
            ModelProviderMapping.owner_user_id == owner_user_id,
        ).to_list()
        existing_provider_model_names = {
            mapping.provider_model_name for mapping in existing_mappings
        }
        pending_models = [
            item for item in models if item[0] not in existing_provider_model_names
        ]
        skipped_count = len(models) - len(pending_models)
        if not pending_models:
            return [], skipped_count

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

        created_models: List[Model] = []
        try:
            for provider_model_name, model in pending_models:
                created_model = await self._model_repo.create_model(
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
            for created_model in reversed(created_models):
                try:
                    await self._model_repo.delete_model(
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

    async def bind_model_to_provider(
        self,
        model_id: PydanticObjectId,
        provider_id: PydanticObjectId,
        provider_model_name: str,
        only_system_model: bool = False,
        owner_user_id: Optional[str] = None,
        input_billing_ratio: Decimal = Decimal("1"),
        cached_input_billing_ratio: Decimal = Decimal("1"),
        output_billing_ratio: Decimal = Decimal("1"),
        supported_runtime_option_paths: Optional[List[str]] = None,
        is_preferred: bool = True,
        is_active: bool = True,
    ) -> ModelProviderMapping:
        if only_system_model:
            await self._model_repo.get_model(model_id, ModelScope.SYSTEM)
        else:
            await self._model_repo.get_accessible_model(model_id, owner_user_id)

        provider = await Provider.find_one(
            Provider.id == provider_id,
            Provider.owner_user_id == owner_user_id,
        )
        if provider is None:
            raise ServiceException(ChatErrorCode.PROVIDER_NOT_FOUND)

        mapping = await ModelProviderMapping.find_one(
            ModelProviderMapping.model_id == model_id,
            ModelProviderMapping.provider_id == provider_id,
            ModelProviderMapping.owner_user_id == owner_user_id,
        )

        now = datetime.now(timezone.utc)
        is_preferred = is_preferred if is_active else False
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
                if is_preferred:
                    await self._clear_preferred_mappings(model_id, owner_user_id, now)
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
            if is_preferred and not mapping.is_preferred:
                await self._clear_preferred_mappings(model_id, owner_user_id, now)
            mapping.is_preferred = is_preferred
            mapping.is_active = is_active
            await mapping.save()
        except DuplicateKeyError:
            raise ServiceException(ChatErrorCode.MODEL_MAPPING_ALREADY_EXISTS)
        return mapping

    async def unbind_model_from_provider(
        self,
        model_id: PydanticObjectId,
        provider_id: PydanticObjectId,
        only_system_model: bool = False,
        owner_user_id: Optional[str] = None,
    ) -> None:
        if only_system_model:
            await self._model_repo.get_model(model_id, ModelScope.SYSTEM)
        else:
            await self._model_repo.get_accessible_model(model_id, owner_user_id)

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

    async def resolve_model_for_chat(
        self,
        model_id: PydanticObjectId,
        user_id: str,
        provider_id: Optional[PydanticObjectId] = None,
        runtime_options: Optional[dict[str, Any]] = None,
    ) -> ModelRequestInfo:
        model = await self._model_repo.get_accessible_model(
            model_id,
            user_id,
            active_only=True,
        )

        mapping: ModelProviderMapping | None = None
        if provider_id is not None:
            mapping = await ModelProviderMapping.find_one(
                ModelProviderMapping.model_id == model.id,
                ModelProviderMapping.provider_id == provider_id,
                ModelProviderMapping.is_active == True,
            )
            if mapping is None or (
                mapping.owner_user_id is not None and mapping.owner_user_id != user_id
            ):
                raise ServiceException(ChatErrorCode.MODEL_MAPPING_NOT_FOUND)
        else:
            mappings = await ModelProviderMapping.find(
                ModelProviderMapping.model_id == model.id,
                ModelProviderMapping.owner_user_id == user_id,
                ModelProviderMapping.is_active == True,
            ).sort("-is_preferred", "+priority", "+created_at").limit(1).to_list()
            if mappings:
                mapping = mappings[0]
            elif model.scope is ModelScope.SYSTEM:
                mappings = await ModelProviderMapping.find(
                    ModelProviderMapping.model_id == model.id,
                    ModelProviderMapping.owner_user_id == None,
                    ModelProviderMapping.is_active == True,
                ).sort("-is_preferred", "+priority", "+created_at").limit(1).to_list()
                if mappings:
                    mapping = mappings[0]
            if mapping is None:
                raise ServiceException(ChatErrorCode.MODEL_MAPPING_NOT_FOUND)

        provider = await Provider.find_one(
            Provider.id == mapping.provider_id,
            Provider.owner_user_id == mapping.owner_user_id,
            Provider.is_active == True,
        )
        if provider is None:
            raise ServiceException(ChatErrorCode.PROVIDER_NOT_FOUND)
        return ModelRequestInfo(
            model=model,
            mapping=mapping,
            provider=provider,
            runtime_options=runtime_options or {},
        )

    @staticmethod
    async def _list_mappings_for_model(
        model_id: PydanticObjectId,
        user_id: Optional[str],
    ) -> List[ModelProviderMapping]:
        return await ModelProviderMapping.find({
            "model_id": model_id,
            "owner_user_id": {"$in": [user_id, None]},
        }).sort("-is_active", "-is_preferred", "+priority", "+created_at").to_list()

    @staticmethod
    async def _clear_preferred_mappings(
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

    @staticmethod
    async def _promote_next_preferred_mapping(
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
