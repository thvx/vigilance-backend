"""
services/ingestion/camera_worker.py
────────────────────────────────────
One worker per camera. Supports:
  - Hikvision ISAPI snapshot (for real NVR cameras)
  - RTSP via OpenCV (for standard IP cameras)
  - Mock frame generation (fallback)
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

FRAMES_DIR      = Path(os.getenv("FRAMES_DIR", "/tmp/frames"))
TARGET_FPS      = int(os.getenv("TARGET_FPS", "5"))
FRAME_INTERVAL  = 1.0 / TARGET_FPS
RECONNECT_DELAY = 5.0
JPEG_QUALITY    = 85

HIK_USER     = os.getenv("HIK_USER", "admin")
HIK_PASSWORD = os.getenv("HIK_PASSWORD", "Esecu2024")


class ISAPICapture:
    def __init__(self, ip: str, channel: int, user: str, password: str) -> None:
        self.url      = f"http://{ip}/ISAPI/Streaming/channels/{channel}01/picture"
        self.user     = user
        self.password = password

    def get_frame(self) -> np.ndarray | None:
        try:
            import requests
            from requests.auth import HTTPDigestAuth
            resp = requests.get(
                self.url,
                auth=HTTPDigestAuth(self.user, self.password),
                timeout=3,
            )
            if resp.status_code != 200:
                return None
            data  = np.frombuffer(resp.content, dtype=np.uint8)
            frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
            return frame
        except Exception as exc:
            log.debug("ISAPI snapshot error: %s", exc)
            return None


class CameraWorker:
    def __init__(self, camera: dict, redis: RedisStreams) -> None:
        self.camera    = camera
        self.redis     = redis
        self.cam_id    = camera["id"]
        self.rtsp_url  = camera["rtsp_url"]
        self.model     = camera.get("model", "").lower()
        self.frame_dir = FRAMES_DIR / self.cam_id
        self.frame_dir.mkdir(parents=True, exist_ok=True)

        self._isapi: ISAPICapture | None = None
        if self.model == "hikvision":
            channel      = camera.get("isapi_channel", 1)
            ip           = camera.get("ip", "")
            self._isapi  = ISAPICapture(ip, channel, HIK_USER, HIK_PASSWORD)

        self._cap: cv2.VideoCapture | None = None
        self._mock_gen: MockFrameGenerator | None = None
        self._use_mock = os.environ.get("MOCK_FRAMES", "").lower() == "true"
        self._status   = CameraStatus.OFFLINE
        self._connection_attempts = 0

    async def run(self) -> None:
        log.info("[%s] Worker started (model=%s)", self.cam_id, self.model)
        while True:
            try:
                await self._connect()
                await self._capture_loop()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.warning("[%s] Stream error: %s", self.cam_id, exc)
                await self._set_status(CameraStatus.WARNING, reason=str(exc))
                if not self._use_mock and self.model != "hikvision":
                    self._connection_attempts += 1
                    if self._connection_attempts >= 3:
                        log.info("[%s] Switching to mock", self.cam_id)
                        self._use_mock = True
                        self._mock_gen = MockFrameGenerator(self.cam_id)
            finally:
                self._release()
            await asyncio.sleep(RECONNECT_DELAY if not self._use_mock else 0.5)

    async def _connect(self) -> None:
        if self.model == "hikvision":
            loop  = asyncio.get_event_loop()
            frame = await loop.run_in_executor(None, self._isapi.get_frame)
            if frame is None:
                raise RuntimeError(f"ISAPI not reachable: {self._isapi.url}")
            await self._set_status(CameraStatus.ONLINE, reason="ISAPI connected")
            log.info("[%s] ISAPI connected → %s", self.cam_id, self._isapi.url)
            return

        if self._use_mock:
            if self._mock_gen is None:
                self._mock_gen = MockFrameGenerator(self.cam_id)
            await self._set_status(CameraStatus.ONLINE, reason="(mock frames)")
            return

        loop      = asyncio.get_event_loop()
        self._cap = await loop.run_in_executor(None, self._open_capture)
        if not self._cap.isOpened():
            raise RuntimeError(f"Cannot open stream: {self.rtsp_url}")
        await self._set_status(CameraStatus.ONLINE)
        log.info("[%s] RTSP connected", self.cam_id)

    def _open_capture(self) -> cv2.VideoCapture:
        cap = cv2.VideoCapture(self.rtsp_url, cv2.CAP_FFMPEG)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    async def _capture_loop(self) -> None:
        loop = asyncio.get_event_loop()
        last_frame_time    = 0.0
        consecutive_failures = 0

        while True:
            now     = time.monotonic()
            elapsed = now - last_frame_time

            if elapsed < FRAME_INTERVAL:
                await asyncio.sleep(FRAME_INTERVAL - elapsed)
                continue

            t_start = time.monotonic()

            if self.model == "hikvision":
                frame = await loop.run_in_executor(None, self._isapi.get_frame)
                ret   = frame is not None
            elif self._use_mock:
                frame = await loop.run_in_executor(None, self._mock_gen.generate_frame)
                ret   = True
            else:
                ret, frame = await loop.run_in_executor(None, self._cap.read)

            if not ret or frame is None:
                consecutive_failures += 1
                if consecutive_failures >= 10:
                    raise RuntimeError("Too many consecutive read failures")
                await asyncio.sleep(0.1)
                continue

            consecutive_failures = 0
            last_frame_time      = time.monotonic()
            latency_ms           = (last_frame_time - t_start) * 1000

            timestamp  = datetime.now(timezone.utc).isoformat()
            frame_path = await loop.run_in_executor(
                None, self._save_frame, frame, timestamp
            )

            event = FrameEvent(
                camera_id=self.cam_id,
                frame_path=str(frame_path),
                timestamp=timestamp,
            )
            await self.redis.publish(StreamKey.FRAMES, event)
            await self._publish_metric(1.0 / max(elapsed, 0.001), latency_ms)

    def _save_frame(self, frame: np.ndarray, timestamp: str) -> Path:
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
        await self.redis.publish_channel("channel:camera_state", event)
        log.info("[%s] Status → %s", self.cam_id, status.value)

    def _release(self) -> None:
        if self._cap:
            self._cap.release()
            self._cap = None
        self._mock_gen = None