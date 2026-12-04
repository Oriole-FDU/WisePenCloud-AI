from __future__ import annotations

from pathlib import PurePosixPath
from typing import Annotated, Any

from common.core.exceptions import ServiceException
from common.mcp import OutputCacheSpecMeta, OutputCacheStrategy, ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolSelectionMode, ToolUISpecMeta, wisepen_mcp_meta
from common.security import PermissionErrorCode, PermissionException, SecurityContextHolder
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from wisepen_mcp.domain.entities import VersionStatus
from wisepen_mcp.domain.error_codes import McpErrorCode
from wisepen_mcp.service_client import AIAssetClient, FileStorageClient


_MAX_TEXT_ASSET_BYTES = 512 * 1024


def register_read_skill_draft_asset_tool(
    mcp: FastMCP,
    ai_asset_client: AIAssetClient,
    file_storage_client: FileStorageClient,
) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="read_skill_draft_asset",
        policy=ToolPolicyMeta(
            expose_by_default=False,
            selection_mode=ToolSelectionMode.CONTEXTUAL,
            risk_level=ToolRiskLevel.LOW,
            timeout_seconds=15.0,
            persist_output=True,
            required_context_keys=("allowed_skill_ids",),
            required_allowed_builtin_skill_ids=("builtin:skill-creator",),
        ),
        ui_spec=ToolUISpecMeta(display_name="读取 Skill 草稿文件", description="读取当前 Skill 草稿中的 UTF-8 文本文件。"),
        output_cache_spec=OutputCacheSpecMeta(strategy=OutputCacheStrategy.ALWAYS_KEEP_RAW),
        failure_reason="Skill Asset Read Failed",
    ))
    @mcp.tool(
        name="read_skill_draft_asset",
        description=(
            "Read one UTF-8 text asset from the current editable Skill draft after validating that the path belongs "
            "to its manifest. Use this only while creating or editing a Skill draft, and read an existing file before "
            "replacing it with upload_skill_draft_asset. To use a published Skill at runtime, use load_skill and "
            "load_skill_asset instead."
        ),
    )
    async def read_skill_draft_asset(
        resource_id: Annotated[str, Field(description="Existing Wisepen Skill resource id.")],
        path: Annotated[str, Field(description="Absolute POSIX asset path from the current draft manifest, e.g. /SKILL.md or /references/schema.md.")],
    ) -> dict[str, Any]:
        if not SecurityContextHolder.get_user_id():
            raise PermissionException(PermissionErrorCode.NOT_LOGIN)

        return await _read_skill_draft_asset(
            ai_asset_client=ai_asset_client,
            file_storage_client=file_storage_client,
            resource_id=resource_id,
            path=path,
        )


async def _read_skill_draft_asset(
    *,
    ai_asset_client: AIAssetClient,
    file_storage_client: FileStorageClient,
    resource_id: str,
    path: str,
) -> dict[str, Any]:
    resource_id = resource_id.strip()
    if not resource_id:
        raise ServiceException(McpErrorCode.SKILL_ASSET_INVALID, "resource_id must not be blank.")
    normalized_path = _normalize_asset_path(path)
    skill_info = await ai_asset_client.get_skill_info(resource_id)
    current_user_id = str(SecurityContextHolder.get_user_id() or "")
    if not skill_info.owner_id or skill_info.owner_id != current_user_id:
        raise PermissionException(PermissionErrorCode.RESOURCE_UNAUTHORIZED)
    draft_version = skill_info.version + 1
    bundle = await ai_asset_client.get_skill_version_bundle_info(resource_id, draft_version)
    if bundle.status != VersionStatus.DRAFT:
        raise ServiceException(
            McpErrorCode.SKILL_ASSET_INVALID,
            f"requested DRAFT version but received {bundle.status.value if bundle.status else 'UNKNOWN'}.",
        )

    asset = next((item for item in bundle.assets if _asset_full_path(item.path, item.name) == normalized_path), None)
    if asset is None:
        raise ServiceException(McpErrorCode.SKILL_ASSET_INVALID, f"asset path is not in the selected version: {normalized_path}")
    if not asset.object_key:
        raise ServiceException(McpErrorCode.SKILL_ASSET_INVALID, f"asset has no available content: {normalized_path}")
    if asset.size is not None and asset.size > _MAX_TEXT_ASSET_BYTES:
        raise ServiceException(
            McpErrorCode.SKILL_ASSET_INVALID,
            f"asset exceeds the {_MAX_TEXT_ASSET_BYTES}-byte text read limit: {normalized_path}",
        )

    content_bytes = await file_storage_client.get_small_file_content(asset.object_key)
    if len(content_bytes) > _MAX_TEXT_ASSET_BYTES:
        raise ServiceException(
            McpErrorCode.SKILL_ASSET_INVALID,
            f"asset exceeds the {_MAX_TEXT_ASSET_BYTES}-byte text read limit: {normalized_path}",
        )
    try:
        content = content_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ServiceException(McpErrorCode.SKILL_ASSET_INVALID, f"asset is not UTF-8 text: {normalized_path}") from exc

    return {
        "resource_id": resource_id,
        "draft_version": bundle.version,
        "status": bundle.status.value,
        "path": normalized_path,
        "content": content,
        "bytes": len(content_bytes),
    }


def _normalize_asset_path(value: str) -> str:
    path = value.strip()
    if "\\" in path:
        raise ServiceException(McpErrorCode.SKILL_ASSET_INVALID, "path must use POSIX '/' separators.")
    pure_path = PurePosixPath(path)
    if not path or not pure_path.is_absolute() or pure_path.anchor != "/" or pure_path.as_posix() != path:
        raise ServiceException(McpErrorCode.SKILL_ASSET_INVALID, "path must be an absolute normalized POSIX file path.")
    if path == "/" or path.endswith("/") or any(part in {".", ".."} for part in pure_path.parts[1:]):
        raise ServiceException(McpErrorCode.SKILL_ASSET_INVALID, "path must identify a file without unsafe segments.")
    return path


def _asset_full_path(directory: str, name: str) -> str:
    return f"{directory.rstrip('/')}/{name}"


__all__ = ["register_read_skill_draft_asset_tool"]
