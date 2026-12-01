"""Mongo backend 实现。"""

from pymongo import IndexModel
from pymongo.asynchronous.database import AsyncDatabase

from .acl import MongoResourceAclRepository
from .content import MongoContentStorage
from .publication import MongoPublicationStore

__all__ = ["MongoContentStorage", "MongoPublicationStore", "MongoResourceAclRepository"]


async def ensure_indexes(database: AsyncDatabase) -> None:
    """初始化自有集合的身份约束和查询索引。"""
    await database["document_revisions"].create_indexes(
        [
            IndexModel(
                [("resource_id", 1), ("content_revision", 1)],
                unique=True,
                name="document_resource_revision_unique",
            ),
            IndexModel("structure.sections.section_id", name="document_section_id"),
        ]
    )
    await database["doc_chunks"].create_indexes(
        [
            IndexModel("chunk_id", unique=True, name="chunk_id_unique"),
            IndexModel(
                [("resource_id", 1), ("content_revision", 1), ("chunk_index", 1)],
                unique=True,
                name="chunk_revision_index_unique",
            ),
        ]
    )
    await database["resource_acls"].create_indexes(
        [
            IndexModel("resource_id", unique=True, name="resource_acl_resource_unique"),
            IndexModel("owner_id", name="resource_acl_owner"),
            IndexModel("readable_users", name="resource_acl_readable_user"),
            IndexModel("group_acls.group_id", name="resource_acl_group"),
        ]
    )
    await database["resource_publications"].create_indexes(
        [
            IndexModel(
                "resource_id", unique=True, name="resource_publication_resource_unique"
            ),
            IndexModel(
                [("destroyed", 1), ("resource_id", 1)],
                name="resource_publication_destroyed_resource",
            ),
        ]
    )
