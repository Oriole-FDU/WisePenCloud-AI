from __future__ import annotations

from typing import Annotated, Any, Literal

from common.core.exceptions import ServiceException
from common.mcp import (
    OutputCacheSpecMeta,
    OutputCacheStrategy,
    ToolMeta,
    ToolPolicyMeta,
    ToolRiskLevel,
    ToolUISpecMeta,
    wisepen_mcp_meta,
)
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import NoteCollabClient


def _normalize_block_ids(block_ids: list[str] | None) -> list[str] | None:
    if block_ids is None:
        return None
    normalized = [block_id.strip() for block_id in block_ids]
    if any(not block_id for block_id in normalized):
        raise ServiceException(McpErrorCode.NOTE_AI_REQUEST_INVALID, "block_ids must not contain blank ids.")
    return normalized


def register_read_note_tool(mcp: FastMCP, note_collab_client: NoteCollabClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="read_note",
        policy=ToolPolicyMeta(
            expose_by_default=True,
            risk_level=ToolRiskLevel.LOW,
            timeout_seconds=10.0,
            persist_output=True,
        ),
        ui_spec=ToolUISpecMeta(
            display_name="读取笔记",
            description="以浅层 Markdown 块列表读取当前用户可见的笔记。",
        ),
        output_cache_spec=OutputCacheSpecMeta(strategy=OutputCacheStrategy.ALWAYS_KEEP_RAW),
        failure_reason="Note Read Failed",
    ))
    @mcp.tool(
        name="read_note",
        description=(
            "Preferred tool for reading the latest collaborative state of a visible WisePen Note. Returns a shallow "
            "ordered list of Markdown blocks with stable ids, depth, feature flags, fidelity, and a revision for "
            "edit_note. Use detail='text' normally, detail='outline' for headings, and a scoped detail='rich' read "
            "only when advanced structure must be inspected."
        ),
    )
    async def read_note(
        resource_id: Annotated[
            str,
            Field(min_length=1, description="Visible Note resource id selected or found by search_resources."),
        ],
        detail: Annotated[
            Literal["text", "outline", "rich"],
            Field(description="Amount of block detail to return."),
        ] = "text",
        block_ids: Annotated[
            list[str] | None,
            Field(min_length=1, max_length=50, description="Optional exact block ids to read."),
        ] = None,
        around_block_id: Annotated[
            str | None,
            Field(description="Optional block id whose surrounding context should be read."),
        ] = None,
        before: Annotated[int, Field(ge=0, le=50, description="Context blocks before around_block_id.")] = 5,
        after: Annotated[int, Field(ge=0, le=50, description="Context blocks after around_block_id.")] = 5,
        max_blocks: Annotated[int, Field(ge=1, le=500, description="Maximum returned blocks.")] = 200,
        include_ai_content: Annotated[
            bool,
            Field(description="Include pending AI suggestions when present."),
        ] = True,
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = resource_id.strip()
        if not resource_id:
            raise ServiceException(McpErrorCode.NOTE_AI_REQUEST_INVALID, "resource_id must not be blank.")

        normalized_block_ids = _normalize_block_ids(block_ids)
        normalized_around_block_id = around_block_id.strip() if around_block_id is not None else None
        if around_block_id is not None and not normalized_around_block_id:
            raise ServiceException(McpErrorCode.NOTE_AI_REQUEST_INVALID, "around_block_id must not be blank.")
        if normalized_block_ids and normalized_around_block_id:
            raise ServiceException(
                McpErrorCode.NOTE_AI_REQUEST_INVALID,
                "block_ids and around_block_id cannot be used together.",
            )
        if detail == "rich" and not normalized_block_ids and not normalized_around_block_id and max_blocks > 50:
            raise ServiceException(
                McpErrorCode.NOTE_AI_REQUEST_INVALID,
                "rich reads must select block_ids, around_block_id, or max_blocks <= 50.",
            )

        request: dict[str, Any] = {
            "detail": detail,
            "maxBlocks": max_blocks,
            "includeAiContent": include_ai_content,
        }
        if normalized_block_ids:
            request["blockIds"] = normalized_block_ids
        if normalized_around_block_id:
            request.update({
                "aroundBlockId": normalized_around_block_id,
                "before": before,
                "after": after,
            })
        return await note_collab_client.read_note(resource_id, request)


__all__ = ["register_read_note_tool"]
