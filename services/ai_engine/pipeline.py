"""
AI pipeline — real-time anomaly classification.

Pipeline: YOLO11n (person detector) → MobileNetV2 (embedding) →
circular buffer (32 embeddings/camera) → LSTM classifier.

Flow:
  ingestion feeds jpeg_bytes → clip buffer + sample at 15fps
  each sampled frame → AnomalyClassifier in ThreadPool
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

SAMPLE_INTERVAL_S = 1.0 / 15  # 15 fps classification rate — matches production.target_fps
COOLDOWN_SECONDS = 30.0


class AIPipeline:

    def __init__(self):
        self._classifier = None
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
        from .classifier import AnomalyClassifier
        from .clip_recorder import ClipRecorder

        self._status = "loading"
        log.info("Inicializando AI Pipeline...")

        if not config.AI_ENGINE_ENABLED:
            log.info("AI Engine deshabilitado por configuracion")
            self._status = "disabled"
            self._running = False
            return

        self._clip_recorder = ClipRecorder(output_dir=config.AI_CLIPS_DIR)
        self._executor = ThreadPoolExecutor(
            max_workers=config.AI_INFERENCE_WORKERS,
            thread_name_prefix="ai",
        )

        loop = asyncio.get_event_loop()

        self._classifier = AnomalyClassifier(
            model_path=config.AI_LSTM_MODEL_PATH,
            yolo_model_path=config.AI_YOLO_MODEL_PATH,
            device=config.AI_DEVICE,
            detector_confidence=config.AI_DETECTOR_CONFIDENCE,
            buffer_size=config.AI_BUFFER_SIZE,
            alert_threshold=config.AI_ALERT_THRESHOLD,
        )
        # load() also warms up the MobileNetV2 + LSTM graphs
        loaded = await loop.run_in_executor(self._executor, self._classifier.load)
        if not loaded:
            log.error("Pipeline de anomalias NO disponible — AI deshabilitado")
            self._status = "error_no_model"
            self._running = False
            return

        log.info("Pipeline de anomalias listo (YOLO -> MobileNetV2 -> LSTM)")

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
        if not self._running or not self._classifier or not self._classifier.ready:
            return

        # cooldown per camera
        now = time.time()
        if now - self._last_alert_ts.get(camera_id, 0) < COOLDOWN_SECONDS:
            return

        loop = asyncio.get_event_loop()

        # decode + classify in thread pool (releases GIL)
        result: Optional[ClassificationResult] = await loop.run_in_executor(
            self._executor,
            self._classify_jpeg,
            camera_id,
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

    def _classify_jpeg(self, camera_id: str, jpeg_bytes: bytes) -> Optional[ClassificationResult]:
        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is None:
            return None
        return self._classifier.classify_frame(camera_id, frame)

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

        from services.pa_service import should_trigger_pa, dispatch_pa_for_alert
        if should_trigger_pa(result.severity.value, result.crime_type.value):
            triggered = await dispatch_pa_for_alert(
                camera_id=camera_id,
                alert_type=result.crime_type.value,
                severity=result.severity.value,
                location=alert.description,
                alert_id=alert_id,
            )
            if triggered:
                log.info("PA disparado para %s", camera_id)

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

        if self._classifier:
            stats["classifier"] = self._classifier.get_stats()
        if self._clip_recorder:
            stats["clip_buffers"] = self._clip_recorder.get_buffer_stats()

        return stats


ai_pipeline = AIPipeline()
