"""
30-second ring buffer per camera + MP4 clip writer.

Stores compressed JPEG bytes to keep memory low (~7MB per camera at 5fps).
When an anomaly is detected the buffer is flushed to an MP4 file.
"""

from __future__ import annotations

import logging
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("ai.clip_recorder")

CLIP_DURATION_SECONDS = 30
MAX_BUFFER_FRAMES = 900  # 30s × 30fps cap


@dataclass(frozen=True)
class BufferedFrame:
    jpeg_bytes: bytes
    timestamp: float
    width: int
    height: int


class ClipRecorder:

    def __init__(self, output_dir: str | Path = "data/clips"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._buffers: dict[str, deque[BufferedFrame]] = {}

    def feed(
        self,
        camera_id: str,
        jpeg_bytes: bytes,
        timestamp: float,
        width: int,
        height: int,
    ) -> None:
        buf = self._buffers.setdefault(
            camera_id, deque(maxlen=MAX_BUFFER_FRAMES)
        )
        buf.append(BufferedFrame(jpeg_bytes, timestamp, width, height))

        cutoff = timestamp - CLIP_DURATION_SECONDS
        while buf and buf[0].timestamp < cutoff:
            buf.popleft()

    def save_clip(self, camera_id: str) -> tuple[str | None, str | None]:
        buf = self._buffers.get(camera_id)
        if not buf or len(buf) < 2:
            return None, None

        frames = list(buf)
        if not frames:
            return None, None

        cam_slug = camera_id.replace(":", "_").replace(" ", "_")
        cam_dir = self.output_dir / cam_slug
        cam_dir.mkdir(parents=True, exist_ok=True)

        clip_id = uuid.uuid4().hex[:12]
        ts_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        clip_filename = f"{ts_str}_{clip_id}.mp4"
        thumb_filename = f"{ts_str}_{clip_id}.jpg"
        clip_path = cam_dir / clip_filename
        thumb_path = cam_dir / thumb_filename

        duration = frames[-1].timestamp - frames[0].timestamp
        fps = len(frames) / max(duration, 0.1)
        fps = max(1.0, min(fps, 30.0))

        first = self._decode_frame(frames[0])
        if first is None:
            return None, None
        h, w = first.shape[:2]

        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(clip_path), fourcc, fps, (w, h))

        if not writer.isOpened():
            log.error("No se pudo crear VideoWriter para %s", clip_path)
            return None, None

        mid_idx = len(frames) // 2
        thumb_saved = False

        for i, bf in enumerate(frames):
            decoded = self._decode_frame(bf)
            if decoded is None:
                continue
            if decoded.shape[:2] != (h, w):
                decoded = cv2.resize(decoded, (w, h))
            writer.write(decoded)

            if i == mid_idx and not thumb_saved:
                cv2.imwrite(str(thumb_path), decoded, [cv2.IMWRITE_JPEG_QUALITY, 85])
                thumb_saved = True

        writer.release()

        if not clip_path.exists() or clip_path.stat().st_size < 1024:
            log.warning("Clip vacio o corrupto: %s", clip_path)
            clip_path.unlink(missing_ok=True)
            thumb_path.unlink(missing_ok=True)
            return None, None

        clip_url = f"/media/clips/{cam_slug}/{clip_filename}"
        thumb_url = f"/media/clips/{cam_slug}/{thumb_filename}"

        log.info(
            "Clip guardado: %s (%d frames, %.1fs, %.1f fps)",
            clip_path.name, len(frames), duration, fps,
        )
        return clip_url, thumb_url

    def get_buffer_stats(self) -> dict[str, dict]:
        stats = {}
        for cam_id, buf in self._buffers.items():
            if buf:
                duration = buf[-1].timestamp - buf[0].timestamp
                stats[cam_id] = {
                    "frames": len(buf),
                    "duration_s": round(duration, 1),
                    "memory_kb": sum(len(f.jpeg_bytes) for f in buf) // 1024,
                }
        return stats

    @staticmethod
    def _decode_frame(bf: BufferedFrame) -> np.ndarray | None:
        try:
            arr = np.frombuffer(bf.jpeg_bytes, dtype=np.uint8)
            return cv2.imdecode(arr, cv2.IMREAD_COLOR)
        except Exception:
            return None
