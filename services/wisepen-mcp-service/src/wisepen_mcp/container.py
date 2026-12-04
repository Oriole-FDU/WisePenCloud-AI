import redis.asyncio as aioredis
from dependency_injector import containers, providers
from v2.nacos import NacosNamingService

from common.cloud.service_discovery import ServiceDiscovery
from common.http.rpc_client import RpcClient
from wisepen_mcp.core.config.app_settings import settings
from wisepen_mcp.core.config.bootstrap_settings import bootstrap_settings
from wisepen_mcp.core.config.nacos import nacos_client_manager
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


async def _provide_nacos_naming() -> NacosNamingService:
    return await nacos_client_manager.get_naming_client()


class Container(containers.DeclarativeContainer):
    service_discovery = providers.Singleton(
        ServiceDiscovery,
        naming_client_provider=providers.Object(_provide_nacos_naming),
        group_name=bootstrap_settings.NACOS_GROUP,
        default_strategy=settings.rpc.lb_strategy,
        cache_ttl_seconds=settings.service_discovery.cache_ttl_seconds,
    )
    rpc_client = providers.Singleton(
        RpcClient,
        discovery=service_discovery,
        from_source_secret=settings.security.from_source_secret,
        timeout=settings.rpc.default_timeout_seconds,
        retries=settings.rpc.default_retries,
        default_strategy=settings.rpc.lb_strategy,
    )
    ai_asset_client = providers.Singleton(
        AIAssetClient,
        rpc=rpc_client,
    )
    note_collab_client = providers.Singleton(
        NoteCollabClient,
        rpc=rpc_client,
    )
    resource_client = providers.Singleton(
        ResourceClient,
        rpc=rpc_client,
    )
    document_client = providers.Singleton(
        DocumentClient,
        rpc=rpc_client,
    )
    file_storage_client = providers.Singleton(
        FileStorageClient,
        rpc=rpc_client,
    )
    media_client = providers.Singleton(
        MediaClient,
        rpc=rpc_client,
    )
    note_client = providers.Singleton(
        NoteClient,
        rpc=rpc_client,
    )
    questionnaire_client = providers.Singleton(
        QuestionnaireClient,
        rpc=rpc_client,
    )
    user_client = providers.Singleton(
        UserClient,
        rpc=rpc_client,
    )
    redis_client = providers.Singleton(
        aioredis.from_url,
        settings.redis.url,
        decode_responses=True,
    )


container = Container()
