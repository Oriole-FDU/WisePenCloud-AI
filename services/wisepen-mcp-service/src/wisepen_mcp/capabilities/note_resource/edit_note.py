from __future__ import annotations

from typing import Annotated, Any, Literal

from common.core.exceptions import ServiceException
from common.mcp import ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import NoteCollabClient


class ReplaceTextEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["replace_text"]
    block_id: Annotated[str, Field(min_length=1, description="Block id returned by read_note or grep_note.")]
    old_text: Annotated[str, Field(min_length=1, description="Exact unique visible text to replace in this block.")]
    new_text: str = Field(description="Replacement text; the matched leaf's style and link are preserved.")


class ReplaceTableCellTextEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["replace_table_cell_text"]
    block_id: Annotated[str, Field(min_length=1, description="Table block id returned by read_note or grep_note.")]
    row: Annotated[int, Field(ge=0, description="Zero-based table row index.")]
    column: Annotated[int, Field(ge=0, description="Zero-based table column index.")]
    old_text: Annotated[str, Field(min_length=1, description="Exact unique visible text to replace in the cell.")]
    new_text: str = Field(description="Replacement text; cell style and table layout are preserved.")


class DeleteBlockEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["delete_block"]
    block_id: Annotated[str, Field(min_length=1, description="Block id to propose deleting.")]


class InsertMarkdownEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["insert_before", "insert_after"]
    anchor_block_id: Annotated[str, Field(min_length=1, description="Existing sibling block used as the anchor.")]
    markdown: Annotated[str, Field(min_length=1, description="Markdown fragment parsed into one or more new blocks.")]


class AppendMarkdownEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["append"]
    markdown: Annotated[str, Field(min_length=1, description="Markdown fragment appended as new top-level blocks.")]


NoteEdit = Annotated[
    ReplaceTextEdit
    | ReplaceTableCellTextEdit
    | DeleteBlockEdit
    | InsertMarkdownEdit
    | AppendMarkdownEdit,
    Field(discriminator="kind"),
]


def _require_non_blank(value: str, field_name: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ServiceException(McpErrorCode.NOTE_AI_REQUEST_INVALID, f"{field_name} must not be blank.")
    return normalized


def _to_sidecar_edit(edit: NoteEdit) -> dict[str, Any]:
    if isinstance(edit, ReplaceTextEdit):
        if not edit.old_text.strip():
            raise ServiceException(McpErrorCode.NOTE_AI_REQUEST_INVALID, "old_text must not be blank.")
        return {
            "kind": "replaceText",
            "blockId": _require_non_blank(edit.block_id, "block_id"),
            "oldText": edit.old_text,
            "newText": edit.new_text,
        }
    if isinstance(edit, ReplaceTableCellTextEdit):
        if not edit.old_text.strip():
            raise ServiceException(McpErrorCode.NOTE_AI_REQUEST_INVALID, "old_text must not be blank.")
        return {
            "kind": "replaceTableCellText",
            "blockId": _require_non_blank(edit.block_id, "block_id"),
            "row": edit.row,
            "column": edit.column,
            "oldText": edit.old_text,
            "newText": edit.new_text,
        }
    if isinstance(edit, InsertMarkdownEdit):
        if not edit.markdown.strip():
            raise ServiceException(McpErrorCode.NOTE_AI_REQUEST_INVALID, "markdown must not be blank.")
        return {
            "kind": "insertBefore" if edit.kind == "insert_before" else "insertAfter",
            "anchorBlockId": _require_non_blank(edit.anchor_block_id, "anchor_block_id"),
            "markdown": edit.markdown,
        }
    if isinstance(edit, AppendMarkdownEdit):
        if not edit.markdown.strip():
            raise ServiceException(McpErrorCode.NOTE_AI_REQUEST_INVALID, "markdown must not be blank.")
        return {"kind": "append", "markdown": edit.markdown}
    return {
        "kind": "deleteBlock",
        "blockId": _require_non_blank(edit.block_id, "block_id"),
    }


def register_edit_note_tool(mcp: FastMCP, note_collab_client: NoteCollabClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="edit_note",
        policy=ToolPolicyMeta(
            expose_by_default=True,
            risk_level=ToolRiskLevel.MEDIUM,
            timeout_seconds=15.0,
            persist_output=True,
        ),
        ui_spec=ToolUISpecMeta(
            display_name="编辑笔记",
            description="原子应用保留未修改结构的笔记编辑建议。",
        ),
        failure_reason="Note Edit Failed",
    ))
    @mcp.tool(
        name="edit_note",
        description=(
            "Preferred tool for proposing exact edits to an editable WisePen Note. Read or grep the note first and "
            "pass the latest revision and stable block ids. Exact text and table-cell replacements preserve existing "
            "styles and layout; insert_before, insert_after, and append accept Markdown fragments. Any conflict rejects "
            "the entire batch instead of guessing. Use read_note_xml and apply_note_patch when an advanced edit "
            "requires exact low-level content or structure that this semantic schema cannot represent."
        ),
    )
    async def edit_note(
        resource_id: Annotated[str, Field(min_length=1, description="Editable Note resource id.")],
        revision: Annotated[
            str,
            Field(pattern=r"^yjs-v1:", description="Revision returned by read_note or grep_note."),
        ],
        edits: Annotated[
            list[NoteEdit],
            Field(min_length=1, max_length=100, description="Atomic semantic edits."),
        ],
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = _require_non_blank(resource_id, "resource_id")
        revision = _require_non_blank(revision, "revision")
        return await note_collab_client.edit_note(
            resource_id,
            {
                "version": revision,
                "edits": [_to_sidecar_edit(edit) for edit in edits],
            },
        )


__all__ = ["register_edit_note_tool"]
