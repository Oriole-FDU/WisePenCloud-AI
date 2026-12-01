from __future__ import annotations

from typing import Any

from common.core.exceptions import RpcError
from common.http.rpc_client import RpcClient


_MEDIA_SERVICE_NAME = "wisepen-media-service"
_GET_PLAYBACK_PATH = "/media/getPlayback"
_GET_VIDEO_MANIFEST_PATH = "/media/getVideoPlaybackManifest"


class MediaClient:
    """当前用户上下文下的媒体播放读取客户端。"""

    def __init__(
        self,
        rpc: RpcClient,
        *,
        service_name: str = _MEDIA_SERVICE_NAME,
    ) -> None:
        self._rpc = rpc
        self._service_name = service_name

    async def get_playback(self, *, resource_id: str) -> dict[str, Any]:
        data = await self._rpc.get(
            self._service_name,
            _GET_PLAYBACK_PATH,
            params={"resourceId": resource_id},
        )
        if not isinstance(data, dict):
            raise RpcError(
                service_name=self._service_name,
                path=_GET_PLAYBACK_PATH,
                msg=f"unexpected data payload: {data!r}",
            )
        return data

    async def get_video_manifest(
        self,
        *,
        resource_id: str,
        manifest_path: str | None = None,
    ) -> str:
        params = {"resourceId": resource_id}
        if manifest_path is not None:
            params["manifestPath"] = manifest_path
        response = await self._rpc.request_raw(
            "GET",
            self._service_name,
            _GET_VIDEO_MANIFEST_PATH,
            params=params,
        )
        if response.status_code // 100 != 2:
            raise RpcError(
                service_name=self._service_name,
                path=_GET_VIDEO_MANIFEST_PATH,
                status=response.status_code,
                msg="media service rejected the manifest request",
            )
        content_type = response.headers.get("content-type", "").lower()
        text = response.text
        if "mpegurl" not in content_type or not text.lstrip().startswith("#EXTM3U"):
            raise RpcError(
                service_name=self._service_name,
                path=_GET_VIDEO_MANIFEST_PATH,
                status=response.status_code,
                msg="media service returned an invalid HLS manifest",
            )
        return text


__all__ = ["MediaClient"]
