from abc import ABC, abstractmethod
from typing import List, Optional

from chat.domain.entities import ChatMessage


class ContextCompactor(ABC):
    """按 token 水位压缩短期上下文，可选地把旧历史并入摘要"""

    @abstractmethod
    async def auto_compact(
        self,
        *,
        session_id: str,
        history: List[ChatMessage],
        existing_summary: Optional[str],
        context_tokens: int,
        context_window_tokens: int,
        high_watermark_ratio: Optional[float] = None,
        low_watermark_ratio: Optional[float] = None,
        summary_prompt: Optional[str] = None,
    ) -> tuple[List[ChatMessage], Optional[str]]:
        """达到高水位后摘要或滑动窗口，返回 (keep, new_summary)"""
        pass

    @abstractmethod
    async def compact(
        self,
        *,
        session_id: str,
        history: List[ChatMessage],
        existing_summary: Optional[str],
        summary_prompt: Optional[str] = None,
    ) -> tuple[List[ChatMessage], Optional[str]]:
        """无视水位立即执行当前 Provider 的压缩策略"""
        pass
