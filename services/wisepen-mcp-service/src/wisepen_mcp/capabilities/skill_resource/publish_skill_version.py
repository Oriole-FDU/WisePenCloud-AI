from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolSelectionMode, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import AIAssetClient


def register_publish_skill_version_tool(mcp: FastMCP, ai_asset_client: AIAssetClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="publish_skill_version",
        policy=ToolPolicyMeta(
            expose_by_default=False,
            selection_mode=ToolSelectionMode.CONTEXTUAL,
            risk_level=ToolRiskLevel.HIGH,
            timeout_seconds=30.0,
            persist_output=True,
            required_context_keys=("allowed_skill_ids",),
            required_allowed_builtin_skill_ids=("builtin:skill-creator",),
        ),
        ui_spec=ToolUISpecMeta(display_name="发布 Skill", description="将当前 Skill 草稿发布为新版本。"),
        failure_reason="Skill Version Publish Failed",
    ))
    @mcp.tool(
        name="publish_skill_version",
        description=(
            "Publish the current draft of a Wisepen Skill as a new immutable version. Call only when the user "
            "explicitly asks to publish this specific Skill after reviewing its current draft files. The current user "
            "must own the Skill and all required assets must be available. This creates the next draft."
        ),
    )
    async def publish_skill_version(
        resource_id: Annotated[str, Field(description="Skill resource id whose current draft should be published.")],
        draft_version: Annotated[int, Field(ge=1, description="Exact draft version just reviewed with get_skill_version_bundle_info(draft=true).")],
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = resource_id.strip()
        if not resource_id:
            raise ServiceException(McpErrorCode.SKILL_INFO_INVALID, "resource_id must not be blank.")

        await ai_asset_client.publish_skill_version(resource_id, draft_version)
        return {
            "resource_id": resource_id,
            "published_version": draft_version,
            "next_draft_version": draft_version + 1,
            "published": True,
        }


__all__ = ["register_publish_skill_version_tool"]
