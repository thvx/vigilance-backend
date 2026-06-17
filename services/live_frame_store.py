"""
Almacenamiento efimero del ultimo frame por camara.

El servidor local ya envia JPEG en base64 al backend central. Para el panel en
vivo solo necesitamos conservar el snapshot mas reciente, no persistir todos
los bytes en la base de datos.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import RLock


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
        self._lock = RLock()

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

        with self._lock:
            self._frames[camera_id] = frame

    def get_latest(self, camera_id: str) -> LiveFrame | None:
        with self._lock:
            return self._frames.get(camera_id)


live_frame_store = LiveFrameStore()
