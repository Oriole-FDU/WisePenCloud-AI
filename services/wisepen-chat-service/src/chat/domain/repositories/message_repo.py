from abc import ABC, abstractmethod
from typing import List, Optional, Tuple
from datetime import datetime
from chat.domain.entities import ChatMessage


class MessageRepository(ABC):
    """冷数据：历史消息仓储接口 (MongoDB)"""

    @abstractmethod
    async def save_messages(self, messages: List[ChatMessage]) -> None: pass

    @abstractmethod
    async def list_session_messages(
        self,
        session_id: str,
        after: datetime = None,
        limit: int = 50,
    ) -> List[ChatMessage]:
        pass

    @abstractmethod
    async def list_session_messages_from_at(
        self,
        session_id: str,
        from_at: datetime | None,
    ) -> List[ChatMessage]:
        """按时间正序返回上下文游标之后的全部未压缩消息"""
        pass

    @abstractmethod
    async def list_session_message_turns_page(
        self,
        session_id: str,
        page: int,
        size: int,
    ) -> Tuple[List[ChatMessage], int]:
        """
        按对话回合分页拉取消息，以 user 消息为回合锚点。
        page=1 返回最新的 `size` 个回合，页码递增返回更早的回合。
        每个回合包含 1 条 user 消息及其后续的 assistant + tool 消息。
        返回 (本页原始消息按时间正序, 总回合数)。
        """
        pass

    @abstractmethod
    async def has_session_messages(self, session_id: str) -> bool:
        pass

    @abstractmethod
    async def get_assistant_message_for_session(
        self,
        session_id: str,
        message_id: str,
    ) -> ChatMessage:
        """返回会话内指定 assistant 消息；目标无效或不存在时抛 CHAT_MESSAGE_NOT_FOUND。"""
        pass

    @abstractmethod
    async def delete_messages_after_target_user_message(self, session_id: str, user_message_id: str) -> ChatMessage:
        """
        删除指定 user 消息及其之后的所有消息，返回被删除的 user 消息
        """
        pass

    @abstractmethod
    async def list_session_messages_all(self, session_id: str) -> List[ChatMessage]:
        """
        按时间正序返回会话全部消息，用于 fork 复制
        """
        pass

    @abstractmethod
    async def search_messages_by_text(
        self,
        keyword: str,
        session_id: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        limit: int = 10,
    ) -> List[ChatMessage]:
        """对 content 字段进行全文检索（依赖 MongoDB Text Index）"""
        pass
