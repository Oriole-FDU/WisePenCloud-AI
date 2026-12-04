from __future__ import annotations

from typing import Annotated, Any

from common.mcp import OutputCacheSpecMeta, OutputCacheStrategy, ToolMeta, ToolPolicyMeta, ToolRiskLevel, ToolUISpecMeta, wisepen_mcp_meta
from mcp.server.fastmcp import FastMCP
from pydantic import Field
from wisepen_mcp.domain.entities import ResourceType
from wisepen_mcp.service_client import ResourceClient


def register_search_resources_tool(mcp: FastMCP, resource_client: ResourceClient) -> None:
    @wisepen_mcp_meta(ToolMeta(
        tool_name="search_resources",
        policy=ToolPolicyMeta(
            expose_by_default=True,
            risk_level=ToolRiskLevel.LOW,
            timeout_seconds=15.0,
            persist_output=True,
        ),
        ui_spec=ToolUISpecMeta(display_name="搜索用户资源", description="按关键词全文搜索当前用户可见的资源，并返回带高亮的匹配项。"),
        output_cache_spec=OutputCacheSpecMeta(strategy=OutputCacheStrategy.ALWAYS_KEEP_RAW),
        failure_reason="User Resource Search Failed",
    ))
    @mcp.tool(
        name="search_resources",
        description=(
            "Search full text and metadata across all Wisepen resources visible to the current user. Use this when "
            "the resource_id is unknown and the user provides a title, phrase, or content clue; use list_resources "
            "instead to browse a resource space or folder. Omit resource_types to search all resource types supported "
            "by the backend, or pass it only to narrow the search to specific types. Returns first-page match metadata "
            "and highlighted snippets, not full resource content."
        ),
    )
    async def search_resources(
        query: Annotated[str, Field(min_length=1, description="Required title, phrase, or content keyword used for full-text and metadata matching.")],
        resource_types: Annotated[
            list[ResourceType] | None,
            Field(description="Optional resource type filter. Omit to search every searchable type; pass one or more ResourceType values only to narrow the search."),
        ] = None,
        limit: Annotated[int, Field(ge=1, le=20, description="Maximum number of matches returned from the first result page.")] = 10,
    ) -> dict[str, Any]:
        resolved_types: list[str] = []
        for resource_type in resource_types or []:
            if resource_type.value not in resolved_types:
                resolved_types.append(resource_type.value)

        page = await resource_client.search_resources(
            keyword=query,
            resource_types=resolved_types or None,
            page=1,
            size=limit,
        )
        items = []
        for item in page.items:
            resource_type = item.resource_type
            if isinstance(resource_type, dict):
                resource_type = resource_type.get("value") or resource_type.get("name") or resource_type.get("extension")
            items.append({
                "resource_id": item.resource_id,
                "resource_type": str(resource_type or "").strip().upper(),
                "resource_name": item.resource_name,
                "highlight_content": item.highlight_content,
                "update_time": item.update_time,
            })
        return {
            "query": query,
            "resource_types": resolved_types or None,
            "total": page.total,
            "items": items,
        }


__all__ = ["register_search_resources_tool"]
