"""
services/ingestion/camera_worker.py
────────────────────────────────────
One worker per camera.  Pulls frames from MediaMTX via RTSP,
writes JPEG to shared /tmp/frames/, publishes FrameEvent to Redis.

Falls back to mock frame generation if real RTSP stream is unavailable.

Design goals:
  • Zero-copy: frames go to disk, only the path travels through Redis.
  • Non-blocking: OpenCV VideoCapture runs in its own thread pool slot.
  • Self-healing: reconnects automatically on stream loss.
  • Mock fallback: Generates test patterns if cameras unavailable.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from frame_generator import MockFrameGenerator
from shared.redis_client import RedisStreams
from shared.schemas import (
    CameraMetric,
    CameraStateEvent,
    CameraStatus,
    FrameEvent,
    StreamKey,
)

log = logging.getLogger(__name__)

FRAMES_DIR = Path(os.getenv("FRAMES_DIR", "/tmp/frames"))
TARGET_FPS = int(os.getenv("TARGET_FPS", "5"))           # Process 5 FPS — sufficient for detection
FRAME_INTERVAL = 1.0 / TARGET_FPS
RECONNECT_DELAY = 5.0                                     # Seconds between reconnect attempts
JPEG_QUALITY = 85


class CameraWorker:
    """
    Pulls one RTSP stream, samples frames at TARGET_FPS,
    and publishes FrameEvent messages to Redis Streams.
    
    Falls back to mock frames if real stream unavailable.
    """

    def __init__(self, camera: dict, redis: RedisStreams) -> None:
        self.camera   = camera
        self.redis    = redis
        self.cam_id   = camera["id"]
        self.rtsp_url = camera["rtsp_url"]
        self.frame_dir = FRAMES_DIR / self.cam_id
        self.frame_dir.mkdir(parents=True, exist_ok=True)

        self._cap: cv2.VideoCapture | None = None
        self._mock_gen: MockFrameGenerator | None = None
        # Enable mock mode if MOCK_FRAMES env var is set, or start trying real RTSP
        self._use_mock = os.environ.get("MOCK_FRAMES", "").lower() == "true"
        self._status = CameraStatus.OFFLINE
        self._fps_samples: list[float] = []
        self._connection_attempts = 0

    # ── Public ────────────────────────────────────────────────────
    async def run(self) -> None:
        """Entry point — runs forever, reconnects on failure."""
        log.info("[%s] Worker started → %s", self.cam_id, self.rtsp_url)
        while True:
            try:
                await self._connect()
                await self._capture_loop()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.warning("[%s] Stream error: %s", self.cam_id, exc)
                await self._set_status(CameraStatus.WARNING, reason=str(exc))
                # Fallback to mock if real stream keeps failing
                if not self._use_mock:
                    self._connection_attempts += 1
                    if self._connection_attempts >= 3:
                        log.info("[%s] Switching to mock frame generation", self.cam_id)
                        self._use_mock = True
                        self._mock_gen = MockFrameGenerator(self.cam_id)
            finally:
                self._release()
            await asyncio.sleep(RECONNECT_DELAY if not self._use_mock else 0.5)

    # ── Private ───────────────────────────────────────────────────
    async def _connect(self) -> None:
        if self._use_mock:
            # Create mock frame generator if not already created
            if self._mock_gen is None:
                self._mock_gen = MockFrameGenerator(self.cam_id)
            await self._set_status(CameraStatus.ONLINE, reason="(mock frames)")
            log.info("[%s] Mock frame generation enabled", self.cam_id)
            return
        
        loop = asyncio.get_event_loop()
        self._cap = await loop.run_in_executor(None, self._open_capture)
        if not self._cap.isOpened():
            raise RuntimeError(f"Cannot open stream: {self.rtsp_url}")
        await self._set_status(CameraStatus.ONLINE)
        log.info("[%s] Stream connected", self.cam_id)

    def _open_capture(self) -> cv2.VideoCapture:
        cap = cv2.VideoCapture(self.rtsp_url, cv2.CAP_FFMPEG)
        # Low-latency buffer settings
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"H264"))
        return cap

    async def _capture_loop(self) -> None:
        loop = asyncio.get_event_loop()
        last_frame_time = 0.0
        consecutive_failures = 0

        while True:
            now = time.monotonic()
            elapsed = now - last_frame_time

            if elapsed < FRAME_INTERVAL:
                await asyncio.sleep(FRAME_INTERVAL - elapsed)
                continue

            t_start = time.monotonic()
            
            # Get frame from real stream or mock generator
            if self._use_mock:
                frame = await loop.run_in_executor(
                    None, self._mock_gen.generate_frame
                )
                ret = True
            else:
                ret, frame = await loop.run_in_executor(None, self._cap.read)

            if not ret or frame is None:
                consecutive_failures += 1
                if consecutive_failures >= 10:
                    raise RuntimeError("Too many consecutive read failures")
                await asyncio.sleep(0.1)
                continue

            consecutive_failures = 0
            last_frame_time = time.monotonic()
            latency_ms = (last_frame_time - t_start) * 1000

            # Write frame to shared memory (disk)
            timestamp = datetime.now(timezone.utc).isoformat()
            frame_path = await loop.run_in_executor(
                None, self._save_frame, frame, timestamp
            )

            # Publish event
            event = FrameEvent(
                camera_id=self.cam_id,
                frame_path=str(frame_path),
                timestamp=timestamp,
            )
            await self.redis.publish(StreamKey.FRAMES, event)

            # Metrics
            fps = 1.0 / max(elapsed, 0.001)
            await self._publish_metric(fps, latency_ms)

    def _save_frame(self, frame: np.ndarray, timestamp: str) -> Path:
        """Write JPEG to /tmp/frames/<cam_id>/latest.jpg (overwrite)."""
        # Keep only the latest frame per camera to save disk space
        path = self.frame_dir / "latest.jpg"
        cv2.imwrite(str(path), frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        return path

    async def _publish_metric(self, fps: float, latency_ms: float) -> None:
        metric = CameraMetric(
            camera_id=self.cam_id,
            timestamp=datetime.now(timezone.utc).isoformat(),
            fps=round(fps, 2),
            latency_ms=round(latency_ms, 2),
            status=self._status,
        )
        await self.redis.publish(StreamKey.METRICS, metric)

    async def _set_status(self, status: CameraStatus, reason: str | None = None) -> None:
        if status == self._status:
            return
        self._status = status
        event = CameraStateEvent(
            camera_id=self.cam_id,
            status=status,
            timestamp=datetime.now(timezone.utc).isoformat(),
            reason=reason,
        )
        await self.redis.publish(StreamKey.CAMERA_STATE, event)
        # Also publish to pub/sub channel for immediate WebSocket fan-out
        await self.redis.publish_channel("channel:camera_state", event)
        log.info("[%s] Status → %s", self.cam_id, status.value)

    def _release(self) -> None:
        if self._cap:
            self._cap.release()
            self._cap = None
        # Mock generator doesn't need cleanup, but clear reference
        if self._mock_gen:
            self._mock_gen = None
