"""Mongo 发布状态：条件 stage/apply 与永久销毁标记，不保存内容或投影。"""

from pydantic import TypeAdapter
from pymongo import ASCENDING, UpdateOne
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from rag.domain.models import ContentRevision
from rag.domain.models.acl import PermissionScope, ResourceAcl
from rag.domain.models.publication import (
    ContentConflictError,
    PublicationAction,
    PublicationStateChangedError,
    ResourcePublicationState,
    RevisionNotStagedError,
)
from rag.domain.storage.publication import PublicationStore

from .acl import decode_resource_acl, read_candidate_filter

_state_adapter = TypeAdapter(ResourcePublicationState)
_states_adapter = TypeAdapter(list[ResourcePublicationState])
_revision_adapter = TypeAdapter(ContentRevision | None)
_BATCH_SIZE = 500  # bulk_write 批大小


class MongoPublicationStore(PublicationStore):
    """显式绑定 resource_publications；条件失败仅分类，不自动重跑写入。"""

    def __init__(self, database: AsyncDatabase) -> None:
        self._database = database
        self._collection = database["resource_publications"]

    async def read_access_inputs(
        self, selection: list[str] | PermissionScope
    ) -> tuple[list[ResourcePublicationState], dict[str, ResourceAcl]]:
        """批量联合读取两类授权事实，精确判权依然由请求快照决定。"""
        # 检索从有索引的正向 ACL 条件起查，精确读取从明确的资源 ID 起查。
        acl_collection = self._database["resource_acls"]
        by_scope = isinstance(selection, PermissionScope)
        if by_scope:
            base, joined = acl_collection, self._collection
            criteria = read_candidate_filter(selection)
        else:
            base, joined = self._collection, acl_collection
            criteria = {"resource_id": {"$in": selection}}
        cursor = await base.aggregate(
            [
                {"$match": criteria},
                {
                    "$lookup": {
                        "from": joined.name,
                        "localField": "resource_id",
                        "foreignField": "resource_id",
                        "as": "joined",
                    }
                },
            ]
        )
        states = []
        acls = {}
        for record in await cursor.to_list(length=None):
            matches = record.pop("joined")
            match = matches[0] if matches else None  # resource_id 由两个集合的唯一索引约束。
            state_record, acl = (match, record) if by_scope else (record, match)
            state = (
                _state_adapter.validate_python(state_record)
                if state_record is not None else None
            )
            if state is not None:
                states.append(state)
            applied = (
                state is not None
                and not state.destroyed
                and state.applied_revision is not None
            )
            if acl is not None and (by_scope or applied):
                acls[acl["resource_id"]] = decode_resource_acl(acl)
        return states, acls

    async def get_states(
        self, resource_ids: list[str]
    ) -> list[ResourcePublicationState]:
        """按 resource_id 批量读取；去重保序，缺失项跳过。"""
        unique_ids = list(dict.fromkeys(resource_ids))
        if not unique_ids:
            return []

        records = await self._collection.find(
            {"resource_id": {"$in": unique_ids}}
        ).to_list(length=None)
        by_id = {
            state.resource_id: state for state in _states_adapter.validate_python(records)
        }
        # $in 结果顺序不保证，按输入顺序还原
        return [by_id[resource_id] for resource_id in unique_ids if resource_id in by_id]

    async def stage_revision(self, revision: ContentRevision) -> PublicationAction:
        """写入 staged 指针；版本冲突或已销毁时返回对应分类。"""
        current = await self._get_state(revision.resource_id)
        action = _stage_action(revision, current)
        if action is not PublicationAction.STAGED:
            return action

        if current is None:
            # 首次 stage：靠唯一索引兜底并发插入
            try:
                state = ResourcePublicationState(
                    revision.resource_id, staged_revision=revision
                )
                await self._collection.insert_one(_state_adapter.dump_python(state))
                return PublicationAction.STAGED
            except DuplicateKeyError:
                pass
        else:
            # 同时固定两个旧指针与销毁标记，避免覆盖观察后已改变的状态
            staged = _revision_adapter.dump_python(
                current.staged_revision, mode="python"
            )
            applied = _revision_adapter.dump_python(
                current.applied_revision, mode="python"
            )
            result = await self._collection.update_one(
                {
                    "resource_id": revision.resource_id,
                    "staged_revision": staged,
                    "applied_revision": applied,
                    "destroyed": current.destroyed,
                },
                {
                    "$set": {
                        "staged_revision": _revision_adapter.dump_python(
                            revision, mode="python"
                        )
                    }
                },
            )
            # 幂等重放可以没有 modified_count，但必须匹配观察到的状态
            if result.matched_count:
                return PublicationAction.STAGED

        # 条件写入未命中：重新读取，把并发变化归类
        action = _stage_action(revision, await self._get_state(revision.resource_id))
        if action is PublicationAction.STAGED:
            raise PublicationStateChangedError(
                f"resource {revision.resource_id} changed during stage"
            )
        return action

    async def apply_revision(self, revision: ContentRevision) -> PublicationAction:
        """把已 staged 的 revision 提升为 applied；未 staged 时抛错。"""
        revision_record = _revision_adapter.dump_python(revision, mode="python")
        result = await self._collection.update_one(
            {
                "resource_id": revision.resource_id,
                "staged_revision": revision_record,
                "destroyed": False,
            },
            {"$set": {"applied_revision": revision_record, "staged_revision": None}},
        )
        if result.matched_count:
            return PublicationAction.APPLIED

        current = await self._get_state(revision.resource_id)
        action = _stage_action(revision, current)
        if action is not PublicationAction.STAGED:
            return action
        if current is not None and current.staged_revision == revision:
            raise PublicationStateChangedError(
                f"resource {revision.resource_id} changed during apply"
            )
        raise RevisionNotStagedError(
            f"revision {revision.content_revision} is not staged"
        )

    async def destroy_resources(self, resource_ids: list[str]) -> None:
        """写入永久销毁标记；不删记录，防止迟到内容被当成首次摄入。"""
        unique_ids = list(dict.fromkeys(resource_ids))
        for start in range(0, len(unique_ids), _BATCH_SIZE):
            operations = [
                UpdateOne(
                    {"resource_id": resource_id},
                    {
                        "$set": {
                            "destroyed": True,
                            "staged_revision": None,
                            "applied_revision": None,
                        },
                        "$setOnInsert": {"resource_id": resource_id},
                    },
                    upsert=True,
                )
                for resource_id in unique_ids[start: start + _BATCH_SIZE]
            ]
            await self._collection.bulk_write(operations, ordered=True)

    async def list_destroyed_resource_ids(
        self, *, after_resource_id: str | None = None, limit: int = 100
    ) -> list[str]:
        query = {"destroyed": True}
        if after_resource_id is not None:
            query["resource_id"] = {"$gt": after_resource_id}
        records = await self._collection.find(
            query,
            sort=[("resource_id", ASCENDING)],
            limit=limit,
        ).to_list(length=limit)
        return [state.resource_id for state in _states_adapter.validate_python(records)]

    async def _get_state(self, resource_id: str) -> ResourcePublicationState | None:
        record = await self._collection.find_one({"resource_id": resource_id})
        return None if record is None else _state_adapter.validate_python(record)


def _stage_action(
    revision: ContentRevision,
    current: ResourcePublicationState | None,
) -> PublicationAction:
    """先淘汰低版本，再解释最高版本冲突；旧版本不进入同版本冲突判断。"""
    if current is None:
        return PublicationAction.STAGED
    if current.destroyed:
        return PublicationAction.DESTROYED

    known_revisions = (current.staged_revision, current.applied_revision)
    for known in known_revisions:
        if known is not None and known.document_version > revision.document_version:
            return PublicationAction.STALE
    for known in known_revisions:
        if (
            known is not None
            and known.document_version == revision.document_version
            and known.content_sha256 != revision.content_sha256
        ):
            raise ContentConflictError(
                f"resource {revision.resource_id} version {revision.document_version} "
                "has conflicting content"
            )
    if current.applied_revision == revision:
        return PublicationAction.ALREADY_APPLIED
    return PublicationAction.STAGED
