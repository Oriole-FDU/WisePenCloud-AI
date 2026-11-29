from abc import ABC, abstractmethod
from typing import Any, List, Optional

from beanie import PydanticObjectId

from chat.domain.entities.model import Model, ModelScope

class ModelRepository(ABC):

    @abstractmethod
    async def get_model(
        self,
        model_id: PydanticObjectId,
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> Model: pass

    @abstractmethod
    async def get_accessible_model(
        self,
        model_id: PydanticObjectId,
        owner_user_id: str,
        active_only: bool = False,
    ) -> Model:
        pass

    @abstractmethod
    async def list_models(
        self,
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> List[Model]:
        pass

    @abstractmethod
    async def create_model(
        self,
        model: Model,
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> Model:
        pass

    @abstractmethod
    async def update_model(
        self,
        model_id: PydanticObjectId,
        updates: dict[str, Any],
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> Model: pass

    @abstractmethod
    async def delete_model(
        self,
        model_id: PydanticObjectId,
        scope: ModelScope,
        owner_user_id: Optional[str] = None,
    ) -> None: pass
