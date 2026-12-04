from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolSelectionMode, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from wisepen_mcp.domain.entities import QuestionnaireCreateRequest, QuestionnaireType
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import QuestionnaireClient


def register_create_questionnaire_tool(mcp: FastMCP, questionnaire_client: QuestionnaireClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="create_questionnaire",
        policy=ToolPolicyMeta(
            expose_by_default=False,
            selection_mode=ToolSelectionMode.CONTEXTUAL,
            risk_level=ToolRiskLevel.MEDIUM,
            timeout_seconds=15.0,
            persist_output=True,
            required_context_keys=("allowed_skill_ids",),
            required_allowed_builtin_skill_ids=("builtin:questionnaire-builder",),
        ),
        ui_spec=ToolUISpecMeta(display_name="创建问卷", description="创建新的空白问卷或考试草稿。"),
        failure_reason="Questionnaire Create Failed",
    ))
    @mcp.tool(
        name="create_questionnaire",
        description=(
            "Create a new empty Wisepen questionnaire or exam draft owned by the current user. Use this only when the "
            "user wants to save a new questionnaire and no resource_id exists yet. It returns resource_id and "
            "draft_version for create_questionnaire_column and update_questionnaire_pages. This tool does not add "
            "questions, publish the questionnaire, or create submissions."
        ),
    )
    async def create_questionnaire(
        title: Annotated[str, Field(description="Display title for the new questionnaire resource.")],
        questionnaire_type: Annotated[QuestionnaireType, Field(description="Business type: QUESTIONNAIRE or EXAM.")],
        description: Annotated[str | None, Field(description="Optional questionnaire description.")] = None,
        mount_target_tag_id: Annotated[str | None, Field(description="Optional personal-space folder/tag id from get_resource_tag_tree.")] = None,
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        title = title.strip()
        if not title:
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "title must not be blank.")
        resolved_mount_target = mount_target_tag_id.strip() if mount_target_tag_id and mount_target_tag_id.strip() else None

        resource_id = await questionnaire_client.create_questionnaire(QuestionnaireCreateRequest(
            title=title,
            description=description.strip() if description is not None else None,
            mount_target_tag_id=resolved_mount_target,
            type=questionnaire_type,
        ))
        return {
            "resource_id": resource_id,
            "draft_version": 1,
            "questionnaire_type": questionnaire_type.value,
            "created": True,
            "published": False,
        }


__all__ = ["register_create_questionnaire_tool"]
