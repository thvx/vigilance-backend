"""
services/alert_engine/engine.py  (entry point: python -m engine)
────────────────────────────────
Consumes DetectionEvent from Redis Streams:
  1. Saves JPEG thumbnail to MinIO
  2. Persists alert to PostgreSQL
  3. Publishes AlertEvent to Redis (stream + pub/sub channel)
  4. Triggers PA if severity warrants it
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import signal
import uuid
from datetime import datetime, timezone
from pathlib import Path

import cv2
from minio import Minio
from minio.error import S3Error
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from correlator import AlertCorrelator, set_camera_zones
from pa_trigger import PATrigger
from shared.redis_client import RedisStreams
from shared.schemas import (
    AlertEvent,
    ConsumerGroup,
    CrimeType,
    DetectionEvent,
    Severity,
    StreamKey,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("alert_engine")

REDIS_URL    = os.environ["REDIS_URL"]
DATABASE_URL = os.environ["DATABASE_URL"]
MINIO_URL    = os.environ["MINIO_URL"].replace("http://", "").replace("https://", "")
MINIO_USER   = os.environ["MINIO_USER"]
MINIO_PASS   = os.environ["MINIO_PASSWORD"]
CAMERAS_CFG  = os.environ.get("CAMERAS_CONFIG", "/config/cameras.json")

BUCKET_THUMBNAILS = "thumbnails"
BUCKET_CLIPS      = "clips"


class AlertEngine:
    def __init__(self, cameras: list[dict]) -> None:
        self._cameras     = {c["id"]: c for c in cameras}
        self.redis        = RedisStreams(REDIS_URL)
        self.correlator   = AlertCorrelator()
        self.pa           = PATrigger()
        self._minio       = self._init_minio()
        self._engine      = create_async_engine(DATABASE_URL, pool_size=5, echo=False)
        self._session_factory = sessionmaker(
            self._engine, class_=AsyncSession, expire_on_commit=False
        )
        set_camera_zones(cameras)

    # ── Lifecycle ─────────────────────────────────────────────────
    async def start(self) -> None:
        await self.redis.connect()
        await self._ensure_buckets()
        log.info("Alert Engine ready — watching %d cameras", len(self._cameras))

        async for _msg_id, fields in self.redis.consume(
            StreamKey.DETECTIONS,
            ConsumerGroup.ALERT_ENGINE,
            consumer="alert_engine_0",
            count=10,
            block_ms=100,
        ):
            asyncio.create_task(self._handle_detection(fields))

    async def stop(self) -> None:
        await self.redis.close()
        await self._engine.dispose()

    # ── Detection handler ─────────────────────────────────────────
    async def _handle_detection(self, fields: dict) -> None:
        try:
            event = _parse_detection(fields)
            camera = self._cameras.get(event.camera_id, {})

            # Save thumbnail
            thumbnail_url = await self._save_thumbnail(event)

            # Correlate with other cameras
            related = self.correlator.get_related_cameras(event)

            # PA decision
            alert_id = str(uuid.uuid4())
            alert = AlertEvent(
                alert_id=alert_id,
                camera_id=event.camera_id,
                camera_name=camera.get("name", event.camera_id),
                location=camera.get("location", "Desconocida"),
                crime_type=event.crime_type,
                severity=event.severity,
                confidence=event.confidence,
                timestamp=event.timestamp,
                clip_url=None,           # Clip generated asynchronously
                thumbnail_url=thumbnail_url,
                pa_triggered=self.pa.should_trigger(
                    AlertEvent(  # Temp object for decision
                        alert_id=alert_id, camera_id=event.camera_id,
                        camera_name="", location=camera.get("location", ""),
                        crime_type=event.crime_type, severity=event.severity,
                        confidence=event.confidence, timestamp=event.timestamp,
                        clip_url=None, thumbnail_url=None, pa_triggered=False,
                    )
                ),
                related_cameras=related,
            )

            # Persist to DB
            await self._persist_alert(alert)

            # Publish to stream + pub/sub channel
            await self.redis.publish(StreamKey.ALERTS, alert)
            await self.redis.publish_channel("channel:alerts", alert)

            if alert.pa_triggered:
                msg = self.pa.build_message(alert)
                log.info("[PA] %s", msg)
                # TODO: Send msg to PA system via HTTP/SIP

            log.info(
                "[%s] Alert %s — %s (%s) conf=%.0f%%",
                event.camera_id, alert_id,
                event.crime_type.value, event.severity.value,
                event.confidence * 100,
            )
        except Exception as exc:
            log.error("Failed to handle detection: %s", exc, exc_info=True)

    # ── MinIO ─────────────────────────────────────────────────────
    def _init_minio(self) -> Minio:
        return Minio(MINIO_URL, access_key=MINIO_USER, secret_key=MINIO_PASS, secure=False)

    async def _ensure_buckets(self) -> None:
        loop = asyncio.get_event_loop()
        for bucket in (BUCKET_THUMBNAILS, BUCKET_CLIPS):
            exists = await loop.run_in_executor(None, self._minio.bucket_exists, bucket)
            if not exists:
                await loop.run_in_executor(None, self._minio.make_bucket, bucket)
                log.info("Created MinIO bucket: %s", bucket)

    async def _save_thumbnail(self, event: DetectionEvent) -> str | None:
        frame = cv2.imread(event.frame_path)
        if frame is None:
            return None
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._upload_thumbnail, frame, event)

    def _upload_thumbnail(self, frame, event: DetectionEvent) -> str:
        _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        data = io.BytesIO(buf.tobytes())
        ts = datetime.now(timezone.utc).strftime("%Y%m%d/%H%M%S")
        key = f"{ts}/{event.camera_id}_{event.frame_id[:8]}.jpg"
        self._minio.put_object(
            BUCKET_THUMBNAILS, key, data, len(buf),
            content_type="image/jpeg",
        )
        return f"/{BUCKET_THUMBNAILS}/{key}"

    # ── PostgreSQL ────────────────────────────────────────────────
    async def _persist_alert(self, alert: AlertEvent) -> None:
        sql = """
            INSERT INTO alerts (
                id, camera_id, camera_name, location,
                crime_type, severity, confidence,
                timestamp, thumbnail_url, pa_triggered, related_cameras
            ) VALUES (
                :id, :camera_id, :camera_name, :location,
                :crime_type, :severity, :confidence,
                :timestamp, :thumbnail_url, :pa_triggered, :related_cameras
            )
        """
        from sqlalchemy import text
        async with self._session_factory() as session:
            await session.execute(text(sql), {
                "id":              alert.alert_id,
                "camera_id":       alert.camera_id,
                "camera_name":     alert.camera_name,
                "location":        alert.location,
                "crime_type":      alert.crime_type.value,
                "severity":        alert.severity.value,
                "confidence":      alert.confidence,
                "timestamp":       alert.timestamp,
                "thumbnail_url":   alert.thumbnail_url,
                "pa_triggered":    alert.pa_triggered,
                "related_cameras": json.dumps(alert.related_cameras),
            })
            await session.commit()


# ── Helpers ───────────────────────────────────────────────────────
def _parse_detection(fields: dict) -> DetectionEvent:
    detections = fields.get("detections", [])
    if isinstance(detections, str):
        import json as _json
        detections = _json.loads(detections)
    return DetectionEvent(
        camera_id=fields["camera_id"],
        frame_id=fields["frame_id"],
        frame_path=fields["frame_path"],
        timestamp=fields["timestamp"],
        crime_type=CrimeType(fields["crime_type"]),
        confidence=float(fields["confidence"]),
        detections=detections,
    )


async def main() -> None:
    cameras = json.loads(Path(CAMERAS_CFG).read_text())
    engine = AlertEngine(cameras)
    loop = asyncio.get_running_loop()

    def _shutdown(*_: object) -> None:
        asyncio.create_task(engine.stop())

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _shutdown)

    await engine.start()


if __name__ == "__main__":
    asyncio.run(main())
