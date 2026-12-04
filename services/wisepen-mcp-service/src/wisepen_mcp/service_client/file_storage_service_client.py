from __future__ import annotations

import base64
import binascii

from common.core.exceptions import RpcError
from common.http.rpc_client import RpcClient


_FILE_STORAGE_SERVICE_NAME = "wisepen-file-storage-service"
_GET_SMALL_FILE_CONTENT_PATH = "/internal/storage/getSmallFileContent"


class FileStorageClient:
    def __init__(
        self,
        rpc: RpcClient,
        *,
        service_name: str = _FILE_STORAGE_SERVICE_NAME,
    ) -> None:
        self._rpc = rpc
        self._service_name = service_name

    async def get_small_file_content(self, object_key: str) -> bytes:
        data = await self._rpc.get(
            self._service_name,
            _GET_SMALL_FILE_CONTENT_PATH,
            params={"objectKey": object_key},
        )
        if not isinstance(data, str):
            raise self._unexpected_payload(data)
        try:
            return base64.b64decode(data, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise self._unexpected_payload(data, exc) from exc

    def _unexpected_payload(self, data: object, cause: Exception | None = None) -> RpcError:
        return RpcError(
            service_name=self._service_name,
            path=_GET_SMALL_FILE_CONTENT_PATH,
            msg=f"unexpected small-file payload type={type(data).__name__} length={len(data) if isinstance(data, str) else 'unknown'}",
            cause=cause,
        )


__all__ = ["FileStorageClient"]
