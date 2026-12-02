from dataclasses import dataclass
from typing import Iterable, Sequence

from chat.domain.entities import ChatMessage, Role
from common.logger import warn


@dataclass(frozen=True)
class HistorySegment:
    """切分上下文窗口时不可拆分的一组消息"""

    messages: tuple[ChatMessage, ...]
    token_count: int


def partition_history(messages: Sequence[ChatMessage]) -> tuple[HistorySegment, ...]:
    """将 assistant 工具调用及其全部工具输出组成不可拆分的历史分段

    孤立的工具输出或不完整的 assistant 工具调用无法组成合法的 Provider 历史
    因此记录其消息 ID 后丢弃，不纳入上下文分段
    """

    segments: list[HistorySegment] = []
    incomplete_messages: list[ChatMessage] = []
    index = 0

    while index < len(messages):
        message = messages[index]

        if message.role == Role.TOOL:
            incomplete_messages.append(message)
            index += 1
            continue

        if message.role != Role.ASSISTANT or not message.tool_calls:
            segments.append(HistorySegment(
                messages=(message,),
                token_count=max(0, message.content_token_count or 0),
            ))
            index += 1
            continue

        tool_messages: list[ChatMessage] = []
        next_index = index + 1
        while next_index < len(messages) and messages[next_index].role == Role.TOOL:
            tool_messages.append(messages[next_index])
            next_index += 1

        expected_ids = [tool_call.call_id for tool_call in message.tool_calls]
        output_ids = [tool_message.tool_call_id for tool_message in tool_messages]
        is_complete = (
            all(expected_ids)
            and len(expected_ids) == len(set(expected_ids))
            and all(output_ids)
            and len(output_ids) == len(set(output_ids))
            and set(output_ids) == set(expected_ids)
        )
        grouped_messages = (message, *tool_messages)
        if is_complete:
            segments.append(HistorySegment(
                messages=grouped_messages,
                token_count=sum(max(0, item.content_token_count or 0) for item in grouped_messages),
            ))
        else:
            incomplete_messages.extend(grouped_messages)
        index = next_index

    if incomplete_messages:
        warn(
            "incomplete history messages omitted from chat context.",
            message_ids=[
                str(message_id)
                for message in incomplete_messages
                if (message_id := getattr(message, "id", None)) is not None
            ],
        )

    return tuple(segments)


def flatten_segments(segments: Iterable[HistorySegment]) -> list[ChatMessage]:
    return [message for segment in segments for message in segment.messages]


def split_segments(
    segments: Sequence[HistorySegment],
    token_budget: int,
) -> tuple[list[ChatMessage], list[ChatMessage]]:
    """在不拆分历史分段的前提下返回 ``(keep, candidates)``"""

    keep: list[HistorySegment] = []
    candidates: list[HistorySegment] = []
    accumulated = 0

    for segment in reversed(segments):
        accumulated += segment.token_count
        if accumulated <= token_budget:
            keep.insert(0, segment)
        else:
            candidates.insert(0, segment)

    return flatten_segments(keep), flatten_segments(candidates)
