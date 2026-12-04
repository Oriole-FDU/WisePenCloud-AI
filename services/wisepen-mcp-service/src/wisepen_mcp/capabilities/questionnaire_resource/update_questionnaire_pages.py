from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolSelectionMode, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from wisepen_mcp.domain.entities import QuestionnairePage, QuestionnairePagesUpdateRequest
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import QuestionnaireClient


def register_update_questionnaire_pages_tool(mcp: FastMCP, questionnaire_client: QuestionnaireClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="update_questionnaire_pages",
        policy=ToolPolicyMeta(
            expose_by_default=False,
            selection_mode=ToolSelectionMode.CONTEXTUAL,
            risk_level=ToolRiskLevel.MEDIUM,
            timeout_seconds=15.0,
            persist_output=True,
            required_context_keys=("allowed_skill_ids",),
            required_allowed_builtin_skill_ids=("builtin:questionnaire-builder",),
        ),
        ui_spec=ToolUISpecMeta(display_name="编排问卷分页", description="保存当前问卷草稿的完整分页结构。"),
        failure_reason="Questionnaire Pages Update Failed",
    ))
    @mcp.tool(
        name="update_questionnaire_pages",
        description=(
            "Replace the complete page layout of the current questionnaire or exam draft. Every page item must use a "
            "columnId returned by create_questionnaire_column or get_questionnaire_version_info(draft=true), and each question may appear "
            "at most once across all pages. The backend sorts supplied indexes and returns normalized page and question "
            "numbers. Pass an empty pages array only when intentionally clearing the layout. This tool does not publish."
        ),
    )
    async def update_questionnaire_pages(
        resource_id: Annotated[str, Field(description="Editable questionnaire resource id.")],
        draft_version: Annotated[int, Field(ge=1, description="Current draft version from create_questionnaire or get_questionnaire_version_info(draft=true).")],
        pages: Annotated[list[QuestionnairePage], Field(description="Complete page list using existing column ids.")],
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = resource_id.strip()
        if not resource_id:
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "resource_id must not be blank.")

        saved_pages = await questionnaire_client.update_questionnaire_pages(QuestionnairePagesUpdateRequest(
            resource_id=resource_id,
            version=draft_version,
            pages=pages,
        ))
        return {
            "resource_id": resource_id,
            "draft_version": draft_version,
            "pages": [page.model_dump(mode="json", by_alias=True) for page in saved_pages],
            "updated": True,
        }


__all__ = ["register_update_questionnaire_pages_tool"]
