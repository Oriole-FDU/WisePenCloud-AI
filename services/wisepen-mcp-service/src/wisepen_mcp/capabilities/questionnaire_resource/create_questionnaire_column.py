from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolSelectionMode, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from wisepen_mcp.domain.entities import ChoiceQuestionnaireColumn, QuestionnaireColumn, QuestionnaireColumnSaveRequest
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import QuestionnaireClient


def register_create_questionnaire_column_tool(mcp: FastMCP, questionnaire_client: QuestionnaireClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="create_questionnaire_column",
        policy=ToolPolicyMeta(
            expose_by_default=False,
            selection_mode=ToolSelectionMode.CONTEXTUAL,
            risk_level=ToolRiskLevel.MEDIUM,
            timeout_seconds=15.0,
            persist_output=True,
            required_context_keys=("allowed_skill_ids",),
            required_allowed_builtin_skill_ids=("builtin:questionnaire-builder",),
        ),
        ui_spec=ToolUISpecMeta(display_name="创建问卷题目", description="向当前问卷草稿添加一道题目。"),
        failure_reason="Questionnaire Column Create Failed",
    ))
    @mcp.tool(
        name="create_questionnaire_column",
        description=(
            "Add one question to the current draft of a Wisepen questionnaire or exam. Omit columnId and every "
            "optionId; the backend returns the saved question with generated ids. Preserve that full returned object. "
            "For a CHOICE exam question, create it without defaultValue, then call update_questionnaire_column with the "
            "returned option ids to set the correct answer. This tool does not place the question on a page or publish."
        ),
    )
    async def create_questionnaire_column(
        resource_id: Annotated[str, Field(description="Questionnaire resource id returned by create_questionnaire.")],
        draft_version: Annotated[int, Field(ge=1, description="Draft version returned by create_questionnaire or get_questionnaire_version_info(draft=true).")],
        column: Annotated[QuestionnaireColumn, Field(description="Complete new question definition; omit generated ids.")],
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = resource_id.strip()
        if not resource_id:
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "resource_id must not be blank.")
        if not column.name.strip():
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "column.name must not be blank.")
        if column.column_id:
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "column.columnId must be omitted when creating a question.")
        if isinstance(column, ChoiceQuestionnaireColumn) and any(option.option_id for option in column.options):
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "optionId must be omitted when creating a choice question.")

        column.name = column.name.strip()
        saved = await questionnaire_client.create_questionnaire_column(QuestionnaireColumnSaveRequest(
            resource_id=resource_id,
            version=draft_version,
            column=column,
        ))
        return {
            "resource_id": resource_id,
            "draft_version": draft_version,
            "column": saved.model_dump(mode="json", by_alias=True),
            "created": True,
        }


__all__ = ["register_create_questionnaire_column_tool"]
