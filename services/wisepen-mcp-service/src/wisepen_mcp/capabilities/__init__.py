__all__ = []
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from wisepen_mcp.capabilities.agent_resource import register_agent_resource_tools
from wisepen_mcp.capabilities.capability import apply_capability_guard, apply_list_tools_filter
from wisepen_mcp.capabilities.tool_category import apply_tool_categories
from wisepen_mcp.capabilities.resource import register_resource_tools
from wisepen_mcp.capabilities.document_resource import register_document_resource_tools
from wisepen_mcp.capabilities.group import register_group_tools
from wisepen_mcp.capabilities.iflytek_transcribe_audio_track import register_iflytek_transcribe_audio_track_tool
from wisepen_mcp.capabilities.media_resource import register_get_video_segment_sources_tool
from wisepen_mcp.capabilities.note_resource import register_note_resource_tools
from wisepen_mcp.capabilities.questionnaire_resource import register_questionnaire_resource_tools
from wisepen_mcp.capabilities.skill_resource import register_skill_resource_tools
from wisepen_mcp.capabilities.user import register_user_tools
from wisepen_mcp.capabilities.web_search import register_web_search_tools
from wisepen_mcp.service_client import (
    AIAssetClient,
    DocumentClient,
    FileStorageClient,
    MediaClient,
    NoteClient,
    NoteCollabClient,
    QuestionnaireClient,
    ResourceClient,
    UserClient,
)


def build_mcp_server(
    *,
    ai_asset_client: AIAssetClient,
    note_collab_client: NoteCollabClient,
    resource_client: ResourceClient,
    document_client: DocumentClient,
    file_storage_client: FileStorageClient,
    media_client: MediaClient,
    note_client: NoteClient,
    questionnaire_client: QuestionnaireClient,
    user_client: UserClient,
) -> FastMCP:
    mcp = FastMCP(
        "wisepen-mcp-service",
        stateless_http=True,
        json_response=True,
        streamable_http_path="/",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )
    apply_capability_guard(mcp)
    register_skill_resource_tools(mcp, ai_asset_client, file_storage_client)
    register_agent_resource_tools(mcp, ai_asset_client)
    register_note_resource_tools(mcp, note_collab_client, resource_client, note_client)
    register_questionnaire_resource_tools(mcp, questionnaire_client)
    register_resource_tools(mcp, resource_client)
    register_document_resource_tools(mcp, resource_client, document_client)
    register_get_video_segment_sources_tool(mcp, media_client)
    register_iflytek_transcribe_audio_track_tool(mcp)
    register_group_tools(mcp, user_client)
    register_user_tools(mcp, user_client)
    register_web_search_tools(mcp)
    apply_tool_categories()
    apply_list_tools_filter(mcp)
    return mcp


__all__ = ["build_mcp_server"]

