from __future__ import annotations

from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import OutputCacheSpecMeta, OutputCacheStrategy, ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolSelectionMode, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from wisepen_mcp.domain.entities import VersionStatus
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import AIAssetClient


def register_get_skill_version_bundle_info_tool(mcp: FastMCP, ai_asset_client: AIAssetClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="get_skill_version_bundle_info",
        policy=ToolPolicyMeta(
            expose_by_default=False,
            selection_mode=ToolSelectionMode.CONTEXTUAL,
            risk_level=ToolRiskLevel.LOW,
            timeout_seconds=15.0,
            persist_output=True,
            required_context_keys=("allowed_skill_ids",),
            required_allowed_builtin_skill_ids=("builtin:skill-creator",),
        ),
        ui_spec=ToolUISpecMeta(display_name="读取 Skill 版本包", description="读取 Skill 发布版本或当前草稿的资产清单。"),
        output_cache_spec=OutputCacheSpecMeta(strategy=OutputCacheStrategy.ALWAYS_KEEP_RAW),
        failure_reason="Skill Version Bundle Load Failed",
    ))
    @mcp.tool(
        name="get_skill_version_bundle_info",
        description=(
            "Read a Skill version bundle and its asset manifest. Leave version empty for the current published "
            "version, pass a published version explicitly for history, or set draft=true for the current editable "
            "draft. version and draft=true are mutually exclusive. This tool is for version management and "
            "pre-publish inspection; it does not load Skill instructions for execution. Use load_skill to execute a "
            "published Skill. While editing the current draft, use read_skill_draft_asset to load text content from "
            "an asset in the returned manifest before modifying it."
        ),
    )
    async def get_skill_version_bundle_info(
        resource_id: Annotated[str, Field(description="Existing Wisepen Skill resource id.")],
        version: Annotated[int | None, Field(ge=1, description="Optional published version; empty uses the current published version.")] = None,
        draft: Annotated[bool, Field(description="Read the current editable draft instead of a published version.")] = False,
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        resource_id = resource_id.strip()
        if not resource_id:
            raise ServiceException(McpErrorCode.SKILL_INFO_INVALID, "resource_id must not be blank.")
        if draft and version is not None:
            raise ServiceException(McpErrorCode.SKILL_INFO_INVALID, "version must be omitted when draft is true.")

        resolved_version = version
        if draft:
            skill_info = await ai_asset_client.get_skill_info(resource_id)
            resolved_version = skill_info.version + 1

        data = await ai_asset_client.get_skill_version_bundle_info(resource_id, resolved_version)
        expected_status = VersionStatus.DRAFT if draft else VersionStatus.PUBLISHED
        if data.status != expected_status:
            raise ServiceException(
                McpErrorCode.SKILL_INFO_INVALID,
                f"requested {expected_status.value} version but received {data.status.value if data.status else 'UNKNOWN'}.",
            )
        return {
            "resource_id": data.resource_id,
            "version": data.version,
            "status": data.status.value,
            "assets": [
                {
                    **asset.model_dump(mode="json"),
                    "full_path": f"{asset.path.rstrip('/')}/{asset.name}",
                }
                for asset in data.assets
            ],
            "draft": draft,
        }


__all__ = ["register_get_skill_version_bundle_info_tool"]
