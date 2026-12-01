"""Mongo ACL 投影仓储。"""

from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from rag.domain.models.acl import GroupResourceAcl, PermissionScope, ResourceAcl
from rag.domain.storage.acl import ResourceAclRepository


class MongoResourceAclRepository(ResourceAclRepository):
    """保存和读取本地 ACL 投影。"""

    def __init__(self, database: AsyncDatabase) -> None:
        self._collection = database["resource_acls"]

    async def get_resource_acls(
        self,
        resource_ids: Sequence[str],
    ) -> Mapping[str, ResourceAcl]:
        # 去重并保持输入顺序；空输入直接返回，避免无意义查询
        unique_resource_ids = list(dict.fromkeys(resource_ids))
        if not unique_resource_ids:
            return {}

        records = await self._collection.find(
            {"resource_id": {"$in": unique_resource_ids}}
        ).to_list(length=None)
        return {record["resource_id"]: decode_resource_acl(record) for record in records}

    async def get_read_candidates(
        self, scope: PermissionScope
    ) -> Mapping[str, ResourceAcl]:
        """用正向授权字段缩小候选；最终允许与否仍由应用层 can_read 判定。"""
        records = await self._collection.find(read_candidate_filter(scope)).to_list(length=None)
        return {record["resource_id"]: decode_resource_acl(record) for record in records}

    async def save(self, resource_acl: ResourceAcl) -> bool:
        fields = asdict(resource_acl)
        resource_id = fields.pop("resource_id")
        # 同版本允许重放；迟到的旧事件不得覆盖新权限。
        revision_filter = {
            "resource_id": resource_id,
            "acl_revision": {"$lte": resource_acl.acl_revision},
        }

        try:
            result = await self._collection.update_one(
                revision_filter,
                {
                    "$set": fields,
                    "$setOnInsert": {"resource_id": resource_id},
                },
                upsert=True,
            )
        except DuplicateKeyError:
            # 并发 upsert 冲突时文档已存在，退化为纯更新
            result = await self._collection.update_one(
                revision_filter, {"$set": fields}
            )
        return bool(result.matched_count or result.upserted_id is not None)

    async def delete(self, resource_id: str) -> None:
        await self._collection.delete_many({"resource_id": resource_id})


def read_candidate_filter(scope: PermissionScope) -> dict:
    """Mongo 正向授权候选条件，供单独读取和与发布状态联合查询复用。"""
    alternatives = [
        {"owner_id": scope.user_id},
        {"readable_users": scope.user_id},
    ]
    joined = scope.joined_group_ids
    if joined:
        alternatives.append({"group_acls.group_id": {"$in": list(joined)}})
    return {"$or": alternatives}


def decode_resource_acl(record: Mapping[str, Any]) -> ResourceAcl:
    # 权限字段缺失时拒绝整个投影，尤其不能把缺失的市场版本视为无限制。
    return ResourceAcl(
        resource_id=record["resource_id"],
        acl_revision=record["acl_revision"],
        owner_id=record["owner_id"],
        readable_users=record["readable_users"],
        excluded_read_users=record["excluded_read_users"],
        group_acls=[
            GroupResourceAcl(
                group["group_id"],
                group["default_readable"],
                group["readable_users"],
                group["excluded_read_users"],
                group["market_offer_version"],
            )
            for group in record["group_acls"]
        ],
    )
