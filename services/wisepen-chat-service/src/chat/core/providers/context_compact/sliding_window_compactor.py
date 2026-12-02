from datetime import datetime, timezone
from typing import List, Optional

from chat.core.config.app_settings import settings
from chat.domain.entities import ChatMessage
from chat.domain.interfaces import ContextCompactor
from chat.domain.repositories import HotContextRepository, SessionRepository
from common.logger import error

from .history_partition import flatten_segments, partition_history, split_segments


class SlidingWindowCompactor(ContextCompactor):
    """不生成摘要，达到高水位时直接移除窗口外的旧历史"""

    def __init__(
        self,
        *,
        session_repo: SessionRepository,
        hot_context_repo: HotContextRepository,
    ):
        self.session_repo = session_repo
        self.hot_context_repo = hot_context_repo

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
        segments = partition_history(history)
        normalized_history = flatten_segments(segments)

        high_ratio = high_watermark_ratio or settings.context.compression.high_watermark_ratio
        if context_tokens < int(context_window_tokens * high_ratio):
            return normalized_history, None

        low_ratio = low_watermark_ratio or settings.context.compression.low_watermark_ratio
        keep, candidates = split_segments(
            segments,
            int(context_window_tokens * low_ratio),
        )
        return await self._slide(
            session_id=session_id,
            history=normalized_history,
            keep=keep,
            candidates=candidates,
        )

    async def compact(
        self,
        *,
        session_id: str,
        history: List[ChatMessage],
        existing_summary: Optional[str],
        summary_prompt: Optional[str] = None,
    ) -> tuple[List[ChatMessage], Optional[str]]:
        segments = partition_history(history)
        normalized_history = flatten_segments(segments)
        return await self._slide(
            session_id=session_id,
            history=normalized_history,
            keep=[],
            candidates=normalized_history,
        )

    async def _slide(
        self,
        *,
        session_id: str,
        history: List[ChatMessage],
        keep: List[ChatMessage],
        candidates: List[ChatMessage],
    ) -> tuple[List[ChatMessage], Optional[str]]:
        if not candidates:
            return history, None

        context_window_start_at = (
            keep[0].created_at if keep else datetime.now(timezone.utc)
        )
        try:
            await self.session_repo.update_context_state(
                session_id=session_id,
                current_summary=None,
                summary_updated_at=None,
                context_window_start_at=context_window_start_at,
            )
        except Exception as e:
            error("chat context window persist failed.", session_id=session_id, exc=e)
            return history, None

        try:
            await self.hot_context_repo.load_messages(session_id, keep)
        except Exception as e:
            error("redis hot context reload failed.", session_id=session_id, exc=e)

        return keep, None
