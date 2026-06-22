"""
AI pipeline — real-time per-frame classification with ONNX (~5-10ms/frame).

ONNX classifier is the primary engine (per-frame, 5+ fps easy on CPU).
VideoMAE is optional and only loaded when explicitly enabled + available.

Flow:
  ingestion feeds jpeg_bytes → clip buffer + sample at 5fps
  each sampled frame → ONNX classify in ThreadPool
  anomaly detected → save 30s clip → create alert → broadcast WebSocket
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Optional

import cv2
import numpy as np

from .schemas import ClassificationResult

log = logging.getLogger("ai.pipeline")

SAMPLE_INTERVAL_S = 0.20  # 5 fps classification rate
COOLDOWN_SECONDS = 30.0


class AIPipeline:

    def __init__(self):
        self._onnx = None
        self._videomae = None
        self._clip_recorder = None
        self._executor: ThreadPoolExecutor | None = None
        self._running = False

        self._last_sample_ts: dict[str, float] = {}
        self._last_alert_ts: dict[str, float] = {}

        self._status = "not_initialized"
        self._total_frames_fed = 0
        self._classifications_per_sec = 0.0
        self._cls_count_window: deque[float] = deque(maxlen=100)

    # ── lifecycle ─────────────────────────────────────────────────

    async def initialize(self, config) -> None:
        from .classifier import ONNXClassifier, VideoMAEClassifier
        from .clip_recorder import ClipRecorder

        self._status = "loading"
        log.info("Inicializando AI Pipeline...")

        self._clip_recorder = ClipRecorder(output_dir=config.AI_CLIPS_DIR)
        self._executor = ThreadPoolExecutor(
            max_workers=config.AI_INFERENCE_WORKERS,
            thread_name_prefix="ai",
        )

        loop = asyncio.get_event_loop()

        # Primary: ONNX (per-frame, fast)
        self._onnx = ONNXClassifier(model_path=config.AI_ONNX_MODEL_PATH)
        onnx_ok = await loop.run_in_executor(self._executor, self._onnx.load)
        if onnx_ok:
            log.info("ONNX classifier listo — clasificacion per-frame habilitada")

            # warm-up: run one dummy inference to JIT-compile ONNX graph
            dummy = np.zeros((64, 64, 3), dtype=np.uint8)
            await loop.run_in_executor(self._executor, self._onnx.classify_frame, dummy)
            log.info("ONNX warm-up completado")
        else:
            log.error("ONNX classifier NO disponible — AI deshabilitado")
            self._status = "error_no_model"
            self._running = False
            return

        # Secondary/optional: VideoMAE (temporal, only if torch available)
        if config.AI_ENGINE_ENABLED:
            try:
                self._videomae = VideoMAEClassifier(
                    model_id=config.AI_VIDEOMAE_MODEL,
                    device=config.AI_DEVICE,
                    half_precision=config.AI_HALF_PRECISION,
                )
                vmae_ok = await loop.run_in_executor(self._executor, self._videomae.load)
                if vmae_ok:
                    log.info("VideoMAE cargado como validador secundario")
                else:
                    log.info("VideoMAE no disponible — usando solo ONNX")
                    self._videomae = None
            except Exception as e:
                log.info("VideoMAE no disponible (%s) — usando solo ONNX", e)
                self._videomae = None

        self._running = True
        self._status = "ready"
        log.info("AI Pipeline listo — clasificacion en tiempo real activa")

    async def shutdown(self) -> None:
        self._running = False
        if self._executor:
            self._executor.shutdown(wait=False)
        self._status = "stopped"

    # ── frame ingestion ───────────────────────────────────────────

    def feed_frame(
        self,
        camera_id: str,
        jpeg_bytes: bytes,
        timestamp: float,
        width: int,
        height: int,
    ) -> None:
        if not self._running:
            return

        self._total_frames_fed += 1

        # always buffer for 30s clip recording
        if self._clip_recorder:
            self._clip_recorder.feed(camera_id, jpeg_bytes, timestamp, width, height)

        # sample at 5fps for classification
        last = self._last_sample_ts.get(camera_id, 0)
        if timestamp - last < SAMPLE_INTERVAL_S:
            return
        self._last_sample_ts[camera_id] = timestamp

        # schedule async classification (non-blocking)
        try:
            loop = asyncio.get_event_loop()
            loop.call_soon(
                lambda cid=camera_id, jb=jpeg_bytes, ts=timestamp: asyncio.ensure_future(
                    self._classify_frame(cid, jb, ts)
                )
            )
        except RuntimeError:
            pass

    # ── per-frame classification ──────────────────────────────────

    async def _classify_frame(
        self,
        camera_id: str,
        jpeg_bytes: bytes,
        timestamp: float,
    ) -> None:
        if not self._running or not self._onnx or not self._onnx.ready:
            return

        # cooldown per camera
        now = time.time()
        if now - self._last_alert_ts.get(camera_id, 0) < COOLDOWN_SECONDS:
            return

        loop = asyncio.get_event_loop()

        # decode + classify in thread pool (releases GIL)
        result: Optional[ClassificationResult] = await loop.run_in_executor(
            self._executor,
            self._onnx_classify_jpeg,
            jpeg_bytes,
        )

        self._cls_count_window.append(time.time())

        if result is None:
            return

        log.info(
            "[%s] Anomalia: %s (%.0f%%) — %s",
            camera_id,
            result.crime_type.value,
            result.confidence * 100,
            result.raw_label,
        )

        self._last_alert_ts[camera_id] = now

        # save clip in thread pool (I/O heavy)
        clip_url, thumbnail_url = None, None
        if self._clip_recorder:
            clip_url, thumbnail_url = await loop.run_in_executor(
                self._executor,
                self._clip_recorder.save_clip,
                camera_id,
            )

        await self._create_alert(camera_id, result, clip_url, thumbnail_url)

    def _onnx_classify_jpeg(self, jpeg_bytes: bytes) -> Optional[ClassificationResult]:
        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is None:
            return None
        return self._onnx.classify_frame(frame)

    # ── alert creation ────────────────────────────────────────────

    async def _create_alert(
        self,
        camera_id: str,
        result: ClassificationResult,
        clip_url: str | None,
        thumbnail_url: str | None,
    ) -> None:
        from database import async_session
        from models import Alert
        from services.ingestion_service import IngestionService, get_external_camera_id
        from websocket_hub import ws_hub

        alert_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        metadata = {
            "ai_model": result.model_used,
            "raw_label": result.raw_label,
            "crime_type": result.crime_type.value,
            "severity": result.severity.value,
            "clip_url": clip_url,
            "thumbnail_url": thumbnail_url,
        }

        async with async_session() as db:
            alert = Alert(
                id=alert_id,
                camera_id=camera_id,
                alert_type=result.crime_type.value,
                confidence=result.confidence,
                severity=result.severity.value,
                description=(
                    f"AI: {result.crime_type.value} detectado "
                    f"({result.raw_label}, {result.confidence:.0%})"
                ),
                alert_metadata=metadata,
                clip_url=clip_url,
                thumbnail_url=thumbnail_url,
                acknowledged=False,
            )
            db.add(alert)
            await db.commit()

        await IngestionService.invalidate_alerts_cache()

        await ws_hub.broadcast_alert(
            {
                "id": alert_id,
                "camera_id": camera_id,
                "external_camera_id": get_external_camera_id(camera_id),
                "alert_type": result.crime_type.value,
                "severity": result.severity.value,
                "confidence": result.confidence,
                "description": alert.description,
                "clip_url": clip_url,
                "thumbnail_url": thumbnail_url,
                "timestamp": now.isoformat(),
                "model": result.model_used,
            },
            camera_id=camera_id,
        )

        log.info("Alerta %s creada → %s", alert_id, result.crime_type.value)

    # ── status ────────────────────────────────────────────────────

    def get_status(self) -> dict:
        # compute recent classification throughput
        now = time.time()
        recent = [t for t in self._cls_count_window if now - t < 5.0]
        cls_per_sec = len(recent) / 5.0 if recent else 0

        stats: dict = {
            "status": self._status,
            "total_frames_fed": self._total_frames_fed,
            "classifications_per_second": round(cls_per_sec, 1),
            "cameras_active": len(self._last_sample_ts),
            "cooldown_seconds": COOLDOWN_SECONDS,
            "sample_fps": 1.0 / SAMPLE_INTERVAL_S,
        }

        if self._onnx:
            stats["onnx"] = self._onnx.get_stats()
        if self._videomae:
            stats["videomae"] = self._videomae.get_stats()
        if self._clip_recorder:
            stats["clip_buffers"] = self._clip_recorder.get_buffer_stats()

        return stats


ai_pipeline = AIPipeline()
