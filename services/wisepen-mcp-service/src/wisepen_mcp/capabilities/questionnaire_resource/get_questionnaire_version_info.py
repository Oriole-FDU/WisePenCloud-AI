from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import OutputCacheSpecMeta, OutputCacheStrategy, ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import QuestionnaireClient


def register_get_questionnaire_version_info_tool(mcp: FastMCP, questionnaire_client: QuestionnaireClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="get_questionnaire_version_info",
        policy=ToolPolicyMeta(expose_by_default=True, risk_level=ToolRiskLevel.LOW, timeout_seconds=15.0, persist_output=True),
        ui_spec=ToolUISpecMeta(display_name="读取问卷版本", description="读取问卷或考试的发布版本或当前草稿。"),
        output_cache_spec=OutputCacheSpecMeta(strategy=OutputCacheStrategy.ALWAYS_KEEP_RAW),
        failure_reason="Questionnaire Load Failed",
    ))
    @mcp.tool(
        name="get_questionnaire_version_info",
        description=(
            "Read a questionnaire or exam version definition. Leave version empty for the current published version, "
            "pass a published version explicitly for history, or set draft=true for the current editable draft. "
            "version and draft=true are mutually exclusive. This tool never creates submissions or changes content."
        ),
    )
    async def get_questionnaire_version_info(
        resource_id: Annotated[str, Field(description="Questionnaire resource id from list_resources or search_resources.")],
        version: Annotated[int | None, Field(ge=1, description="Optional published version; omit for the current published version.")] = None,
        draft: Annotated[bool, Field(description="Read the current editable draft instead of a published version.")] = False,
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = resource_id.strip()
        if not resource_id:
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "resource_id must not be blank.")

        if draft and version is not None:
            raise ServiceException(McpErrorCode.QUESTIONNAIRE_REQUEST_INVALID, "version must be omitted when draft is true.")

        if draft:
            info = await questionnaire_client.get_questionnaire_draft(resource_id)
            status = "DRAFT"
        else:
            info = await questionnaire_client.get_questionnaire(resource_id, version)
            status = "PUBLISHED"
        definition = info.questionnaire_version_info
        return {
            "resource_id": resource_id,
            "version": definition.version,
            "status": status,
            "definition": definition.model_dump(mode="json", by_alias=True),
            "resource_info": info.resource_info,
            "authors_display": info.authors_display,
            "draft": draft,
        }


__all__ = ["register_get_questionnaire_version_info_tool"]
