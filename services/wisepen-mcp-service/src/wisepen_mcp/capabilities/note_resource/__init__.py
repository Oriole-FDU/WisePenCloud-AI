from mcp.server.fastmcp import FastMCP
from wisepen_mcp.capabilities.note_resource.apply_note_patch import register_apply_note_patch_tool
from wisepen_mcp.capabilities.note_resource.create_note import register_create_note_tool
from wisepen_mcp.capabilities.note_resource.edit_note import register_edit_note_tool
from wisepen_mcp.capabilities.note_resource.grep_note import register_grep_note_tool
from wisepen_mcp.capabilities.note_resource.read_note_xml import register_read_note_xml_tool
from wisepen_mcp.capabilities.note_resource.read_note import register_read_note_tool
from wisepen_mcp.capabilities.note_resource.read_note_resource_text import register_read_note_resource_text_tool
from wisepen_mcp.capabilities.note_resource.write_note import register_write_note_tool
from wisepen_mcp.service_client import NoteClient, NoteCollabClient, ResourceClient


def register_note_resource_tools(
    mcp: FastMCP,
    note_collab_client: NoteCollabClient,
    resource_client: ResourceClient,
    note_client: NoteClient,
) -> None:
    register_create_note_tool(mcp, note_client)
    register_read_note_tool(mcp, note_collab_client)
    register_grep_note_tool(mcp, note_collab_client)
    register_edit_note_tool(mcp, note_collab_client)
    register_write_note_tool(mcp, note_collab_client)

    # 高层语义工具用于常规流程，XML/Patch 工具保留用于需要精确低层结构的高级编辑
    register_read_note_xml_tool(mcp, note_collab_client)
    register_apply_note_patch_tool(mcp, note_collab_client)
    register_read_note_resource_text_tool(mcp, resource_client, note_client)

__all__ = ["register_note_resource_tools"]
