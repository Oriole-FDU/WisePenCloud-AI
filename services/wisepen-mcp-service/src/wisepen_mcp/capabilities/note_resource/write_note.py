from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import NoteCollabClient


def register_write_note_tool(mcp: FastMCP, note_collab_client: NoteCollabClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="write_note",
        policy=ToolPolicyMeta(
            expose_by_default=True,
            risk_level=ToolRiskLevel.MEDIUM,
            timeout_seconds=30.0,
            persist_output=True,
        ),
        ui_spec=ToolUISpecMeta(
            display_name="写入空笔记",
            description="使用 Markdown 初始化一篇已有的空笔记。",
        ),
        failure_reason="Note Write Failed",
    ))
    @mcp.tool(
        name="write_note",
        description=(
            "Preferred tool for initializing an existing empty WisePen Note from Markdown in one call. It reads the "
            "current revision internally and never overwrites a non-empty note. Use create_note first when a new Note "
            "resource is needed; use edit_note for a note that already contains content. The generated content remains "
            "an AI suggestion subject to user acceptance or rejection."
        ),
    )
    async def write_note(
        resource_id: Annotated[
            str,
            Field(min_length=1, description="Existing empty Note resource id, usually returned by create_note."),
        ],
        markdown: Annotated[str, Field(min_length=1, description="Markdown used to initialize the empty Note.")],
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = resource_id.strip()
        if not resource_id or not markdown.strip():
            raise ServiceException(
                McpErrorCode.NOTE_AI_REQUEST_INVALID,
                "resource_id and markdown must not be blank.",
            )

        snapshot = await note_collab_client.read_note(
            resource_id,
            {
                "detail": "text",
                "maxBlocks": 1,
                "includeAiContent": True,
            },
        )
        revision = snapshot.get("revision")
        if not isinstance(revision, str) or not revision.startswith("yjs-v1:"):
            raise ServiceException(
                McpErrorCode.NOTE_AI_REQUEST_INVALID,
                "note service returned an invalid revision.",
            )
        return await note_collab_client.edit_note(
            resource_id,
            {
                "version": revision,
                "edits": [{"kind": "initialize", "markdown": markdown}],
            },
        )


__all__ = ["register_write_note_tool"]
