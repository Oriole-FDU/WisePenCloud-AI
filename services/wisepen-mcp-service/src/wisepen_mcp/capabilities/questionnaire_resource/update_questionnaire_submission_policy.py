from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolSelectionMode, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from wisepen_mcp.domain.entities import QuestionnaireDraftSettingsUpdateRequest, QuestionnaireSubmissionPolicy
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import QuestionnaireClient


def register_update_questionnaire_submission_policy_tool(
    mcp: FastMCP,
    questionnaire_client: QuestionnaireClient,
) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="update_questionnaire_submission_policy",
        policy=ToolPolicyMeta(
            expose_by_default=False,
            selection_mode=ToolSelectionMode.CONTEXTUAL,
            risk_level=ToolRiskLevel.MEDIUM,
            timeout_seconds=15.0,
            persist_output=True,
            required_context_keys=("allowed_skill_ids",),
            required_allowed_builtin_skill_ids=("builtin:questionnaire-builder",),
        ),
        ui_spec=ToolUISpecMeta(display_name="更新问卷提交策略", description="更新问卷草稿的填写、提交和答案展示规则。"),
        failure_reason="Questionnaire Submission Policy Update Failed",
    ))
    @mcp.tool(
        name="update_questionnaire_submission_policy",
        description=(
            "Update the current questionnaire draft's submission policy and optional display text. Read the current "
            "draft first and send the complete submission_policy, preserving fields that should not change. This tool "
            "updates the draft only and does not publish it."
        ),
    )
    async def update_questionnaire_submission_policy(
        resource_id: Annotated[str, Field(description="Editable questionnaire resource id.")],
        draft_version: Annotated[int, Field(ge=1, description="Current draft version from get_questionnaire_version_info(draft=true).")],
        submission_policy: Annotated[
            QuestionnaireSubmissionPolicy,
            Field(description="Complete replacement submission policy; preserve all fields that should remain unchanged."),
        ],
        description: Annotated[
            str | None,
            Field(description="Optional questionnaire description update; omit to preserve, empty string clears it."),
        ] = None,
        completion_message: Annotated[
            str | None,
            Field(description="Optional post-submit message update; omit to preserve, empty string clears it."),
        ] = None,
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = resource_id.strip()
        if not resource_id:
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "resource_id must not be blank.")

        await questionnaire_client.update_questionnaire_submission_policy(
            QuestionnaireDraftSettingsUpdateRequest(
                resource_id=resource_id,
                version=draft_version,
                submission_policy=submission_policy,
                description=description,
                completion_message=completion_message,
            ),
        )
        return {
            "resource_id": resource_id,
            "draft_version": draft_version,
            "submission_policy": submission_policy.model_dump(mode="json", by_alias=True),
            "updated": True,
            "published": False,
        }


__all__ = ["register_update_questionnaire_submission_policy_tool"]
