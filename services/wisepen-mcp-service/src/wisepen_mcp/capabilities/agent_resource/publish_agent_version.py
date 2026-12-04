from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import AIAssetClient


def register_publish_agent_version_tool(mcp: FastMCP, ai_asset_client: AIAssetClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="publish_agent_version",
        policy=ToolPolicyMeta(expose_by_default=True, risk_level=ToolRiskLevel.HIGH, timeout_seconds=30.0, persist_output=True),
        ui_spec=ToolUISpecMeta(display_name="发布 Agent", description="将当前 Agent 草稿发布为新版本。"),
        failure_reason="Agent Version Publish Failed",
    ))
    @mcp.tool(
        name="publish_agent_version",
        description=(
            "Publish the current draft of a Wisepen Agent as a new immutable published version. Call only when the "
            "user explicitly asks to publish this specific Agent after reviewing its current draft. The Agent must be "
            "owned by the current user and its draft spec and assets must be publishable. This creates the next draft."
        ),
    )
    async def publish_agent_version(
        resource_id: Annotated[str, Field(description="Agent resource id whose current draft should be published.")],
        draft_version: Annotated[int, Field(ge=1, description="Exact draft version just reviewed with get_agent_version_bundle_info(draft=true).")],
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = resource_id.strip()
        if not resource_id:
            raise ServiceException(McpErrorCode.AGENT_SPEC_INVALID, "resource_id must not be blank.")

        await ai_asset_client.publish_agent_version(resource_id, draft_version)
        return {
            "resource_id": resource_id,
            "published_version": draft_version,
            "next_draft_version": draft_version + 1,
            "published": True,
        }


__all__ = ["register_publish_agent_version_tool"]
