from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import NoteCollabClient


def register_grep_note_tool(mcp: FastMCP, note_collab_client: NoteCollabClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="grep_note",
        policy=ToolPolicyMeta(
            expose_by_default=True,
            risk_level=ToolRiskLevel.LOW,
            timeout_seconds=10.0,
            persist_output=True,
        ),
        ui_spec=ToolUISpecMeta(
            display_name="搜索笔记内容",
            description="在一篇笔记的最新协作内容中定位文本。",
        ),
        failure_reason="Note Grep Failed",
    ))
    @mcp.tool(
        name="grep_note",
        description=(
            "Preferred tool for locating literal text inside one known WisePen Note without loading the whole note. "
            "Use search_resources first when the target note is unknown. Results include the current revision, stable "
            "block id, source, and excerpt and can be followed by a scoped read_note or edit_note call."
        ),
    )
    async def grep_note(
        resource_id: Annotated[str, Field(min_length=1, description="Visible Note resource id to search within.")],
        query: Annotated[str, Field(min_length=1, description="Literal text to find.")],
        case_sensitive: Annotated[bool, Field(description="Whether letter case must match.")] = False,
        max_matches: Annotated[
            int,
            Field(ge=1, le=100, description="Maximum returned block matches."),
        ] = 20,
        block_ids: Annotated[
            list[str] | None,
            Field(min_length=1, max_length=200, description="Optional block ids that limit the search."),
        ] = None,
        include_ai_content: Annotated[
            bool,
            Field(description="Search pending AI suggestions as well as document content."),
        ] = True,
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = resource_id.strip()
        if not resource_id or not query.strip():
            raise ServiceException(
                McpErrorCode.NOTE_AI_REQUEST_INVALID,
                "resource_id and query must not be blank.",
            )

        request: dict[str, Any] = {
            "query": query,
            "caseSensitive": case_sensitive,
            "maxMatches": max_matches,
            "includeAiContent": include_ai_content,
        }
        if block_ids is not None:
            normalized_block_ids = [block_id.strip() for block_id in block_ids]
            if any(not block_id for block_id in normalized_block_ids):
                raise ServiceException(
                    McpErrorCode.NOTE_AI_REQUEST_INVALID,
                    "block_ids must not contain blank ids.",
                )
            request["blockIds"] = normalized_block_ids
        return await note_collab_client.grep_note(resource_id, request)


__all__ = ["register_grep_note_tool"]
