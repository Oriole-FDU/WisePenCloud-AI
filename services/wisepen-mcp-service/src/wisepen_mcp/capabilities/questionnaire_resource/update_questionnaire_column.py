from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolSelectionMode, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from wisepen_mcp.domain.entities import QuestionnaireColumn, QuestionnaireColumnSaveRequest
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import QuestionnaireClient


def register_update_questionnaire_column_tool(mcp: FastMCP, questionnaire_client: QuestionnaireClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="update_questionnaire_column",
        policy=ToolPolicyMeta(
            expose_by_default=False,
            selection_mode=ToolSelectionMode.CONTEXTUAL,
            risk_level=ToolRiskLevel.MEDIUM,
            timeout_seconds=15.0,
            persist_output=True,
            required_context_keys=("allowed_skill_ids",),
            required_allowed_builtin_skill_ids=("builtin:questionnaire-builder",),
        ),
        ui_spec=ToolUISpecMeta(display_name="更新问卷题目", description="更新当前问卷草稿中的一道完整题目。"),
        failure_reason="Questionnaire Column Update Failed",
    ))
    @mcp.tool(
        name="update_questionnaire_column",
        description=(
            "Replace one complete question definition in the current questionnaire or exam draft. Read the current "
            "draft with get_questionnaire_version_info(draft=true), or reuse the complete object returned by "
            "create_questionnaire_column. Preserve its columnId and all existing optionIds, then change only intended "
            "fields. This is required to set a CHOICE exam defaultValue "
            "after the backend generates option ids. This tool does not publish the questionnaire."
        ),
    )
    async def update_questionnaire_column(
        resource_id: Annotated[str, Field(description="Editable questionnaire resource id.")],
        draft_version: Annotated[int, Field(ge=1, description="Current draft version from get_questionnaire_version_info(draft=true).")],
        column: Annotated[QuestionnaireColumn, Field(description="Complete replacement question including its existing columnId.")],
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = resource_id.strip()
        if not resource_id:
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "resource_id must not be blank.")
        if not column.column_id or not column.column_id.strip():
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "column.columnId is required when updating a question.")
        if not column.name.strip():
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "column.name must not be blank.")

        column.column_id = column.column_id.strip()
        column.name = column.name.strip()
        saved = await questionnaire_client.update_questionnaire_column(QuestionnaireColumnSaveRequest(
            resource_id=resource_id,
            version=draft_version,
            column=column,
        ))
        return {
            "resource_id": resource_id,
            "draft_version": draft_version,
            "column": saved.model_dump(mode="json", by_alias=True),
            "updated": True,
        }


__all__ = ["register_update_questionnaire_column_tool"]
