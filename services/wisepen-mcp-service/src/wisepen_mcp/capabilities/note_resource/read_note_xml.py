from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import OutputCacheSpecMeta, OutputCacheStrategy, ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import NoteCollabClient


def register_read_note_xml_tool(mcp: FastMCP, note_collab_client: NoteCollabClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="read_note_xml",
        policy=ToolPolicyMeta(
            expose_by_default=True,
            risk_level=ToolRiskLevel.LOW,
            timeout_seconds=10.0,
            persist_output=True,
        ),
        ui_spec=ToolUISpecMeta(
            display_name="读取笔记 XML",
            description="读取当前用户可见笔记的完整 XML 编辑上下文。",
        ),
        output_cache_spec=OutputCacheSpecMeta(strategy=OutputCacheStrategy.ALWAYS_KEEP_RAW),
        failure_reason="Note Read For Edit Failed",
    ))
    @mcp.tool(
        name="read_note_xml",
        description=(
            "Read a visible WisePen Note as a complete XML editing snapshot. Prefer read_note or grep_note for normal "
            "reading and semantic edits. Use this tool when an advanced edit requires exact low-level structure that "
            "edit_note cannot represent, then pass its version and block ids to apply_note_patch."
        ),
    )
    async def read_note_xml(
        resource_id: Annotated[str, Field(description="Visible Note resource id selected, searched, created, or currently open.")],
        scope: Annotated[dict[str, Any] | None, Field(description="Optional note read scope; omit unless narrowing to known blocks or ranges.")] = None,
        include_ai_content: Annotated[bool | None, Field(description="Whether to include existing AI-authored note content when relevant.")] = None,
        version: Annotated[str | None, Field(description="Version returned by a previous structured read of the same note.")] = None,
    ) -> dict[str, str]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)
        resource_id = resource_id.strip()
        if not resource_id:
            raise ServiceException(McpErrorCode.NOTE_AI_REQUEST_INVALID, "resource_id must not be blank.")
        request: dict[str, Any] = {}
        if scope is not None:
            request["scope"] = scope
        if include_ai_content is not None:
            request["includeAiContent"] = include_ai_content
        if version is not None:
            request["version"] = version
        xml = await note_collab_client.read_note_xml(resource_id, request)
        return {"resource_id": resource_id, "xml": xml}


__all__ = ["register_read_note_xml_tool"]
