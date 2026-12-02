from abc import ABC, abstractmethod
from typing import Optional, List, Tuple
from datetime import datetime
from chat.domain.entities import ChatSession, ResourceAttachmentRef, TemporaryAttachmentRef, SessionStatus


class SessionRepository(ABC):
    """冷数据：会话仓储接口 (MongoDB)"""

    @abstractmethod
    async def create_session(self, session: ChatSession) -> ChatSession: pass

    @abstractmethod
    async def get_session(self, session_id: str) -> ChatSession: pass

    @abstractmethod
    async def get_session_for_user(self, session_id: str, user_id: str) -> ChatSession: pass

    @abstractmethod
    async def get_session_attachments(self, session_id: str, user_id: str) -> Tuple[Optional[List[TemporaryAttachmentRef]], Optional[List[ResourceAttachmentRef]]]: pass

    @abstractmethod
    async def list_sessions_for_user(self, user_id: str, page: int, size: int) -> Tuple[List[ChatSession], int]: pass

    @abstractmethod
    async def update_context_state(
        self,
        session_id: str,
        current_summary: str | None,
        summary_updated_at: datetime | None,
        context_window_start_at: datetime | None,
    ) -> None:
        pass

    @abstractmethod
    async def update_context_tokens(self, session_id: str, context_tokens: int) -> None: pass

    @abstractmethod
    async def delete_session(self, session_id: str, user_id: str) -> None: pass

    @abstractmethod
    async def rename_session(self, session_id: str, user_id: str, new_title: str) -> ChatSession: pass

    @abstractmethod
    async def set_session_pinned(self, session_id: str, user_id: str, is_pinned: bool) -> ChatSession: pass

    @abstractmethod
    async def set_session_agent(
        self,
        session_id: str,
        user_id: str,
        agent_id: str | None,
        agent_version: int | None,
    ) -> ChatSession:
        pass

    @abstractmethod
    async def set_session_capability_preferences(
        self,
        session_id: str,
        user_id: str,
        last_selected_skill_ids: list[str] | None,
        last_tool_selection_default_enabled: bool | None,
        last_tool_selection_overrides: dict[str, bool] | None,
    ) -> ChatSession:
        pass

    @abstractmethod
    async def update_session_status(
        self,
        session_id: str,
        user_id: str,
        status: SessionStatus,
        last_turn_error: str | None = None,
    ) -> ChatSession:
        pass

    @abstractmethod
    async def mark_session_read(self, session_id: str, user_id: str) -> ChatSession:
        pass
