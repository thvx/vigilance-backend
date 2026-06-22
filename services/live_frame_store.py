"""
Ephemeral in-memory store for the latest frame per camera.

Uses asyncio.Lock instead of threading.RLock since all access
is from the async event loop.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class LiveFrame:
    camera_id: str
    server_id: str
    jpeg_bytes: bytes
    timestamp: datetime
    width: int
    height: int


class LiveFrameStore:
    def __init__(self) -> None:
        self._frames: dict[str, LiveFrame] = {}
        self._lock = asyncio.Lock()

    async def set_latest_async(
        self,
        *,
        camera_id: str,
        server_id: str,
        frame_base64: str,
        timestamp: float,
        width: int,
        height: int,
    ) -> None:
        raw_base64 = frame_base64.split(",", 1)[-1]
        jpeg_bytes = base64.b64decode(raw_base64, validate=True)
        frame = LiveFrame(
            camera_id=camera_id,
            server_id=server_id,
            jpeg_bytes=jpeg_bytes,
            timestamp=datetime.fromtimestamp(timestamp, timezone.utc),
            width=width,
            height=height,
        )
        async with self._lock:
            self._frames[camera_id] = frame

    def set_latest(
        self,
        *,
        camera_id: str,
        server_id: str,
        frame_base64: str,
        timestamp: float,
        width: int,
        height: int,
    ) -> None:
        raw_base64 = frame_base64.split(",", 1)[-1]
        jpeg_bytes = base64.b64decode(raw_base64, validate=True)
        frame = LiveFrame(
            camera_id=camera_id,
            server_id=server_id,
            jpeg_bytes=jpeg_bytes,
            timestamp=datetime.fromtimestamp(timestamp, timezone.utc),
            width=width,
            height=height,
        )
        self._frames[camera_id] = frame

    def set_latest_raw(
        self,
        *,
        camera_id: str,
        server_id: str,
        jpeg_bytes: bytes,
        timestamp: float,
        width: int,
        height: int,
    ) -> None:
        frame = LiveFrame(
            camera_id=camera_id,
            server_id=server_id,
            jpeg_bytes=jpeg_bytes,
            timestamp=datetime.fromtimestamp(timestamp, timezone.utc),
            width=width,
            height=height,
        )
        self._frames[camera_id] = frame

    def get_latest(self, camera_id: str) -> LiveFrame | None:
        return self._frames.get(camera_id)


live_frame_store = LiveFrameStore()
