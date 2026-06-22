"""
Frame ingestion pipeline.

Receives frame batches from local servers, stores live snapshots,
broadcasts via WebSocket, and samples metadata to the database.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import List

from sqlalchemy.ext.asyncio import AsyncSession

from models import Frame, Camera
from core.schemas import FrameData
from core.cache import get_cache_manager
from core.metrics import metrics
from services.live_frame_store import live_frame_store
from websocket_hub import ws_hub
from services.ai_engine.pipeline import ai_pipeline

log = logging.getLogger("ingestion_service")

CAMERA_ID_SEPARATOR = ":"
FRAME_METADATA_SAMPLE_SECONDS = 1.0
CAMERA_METADATA_TOUCH_SECONDS = 15.0
_last_saved_frame_by_camera: dict[str, float] = {}
_last_camera_touch_by_camera: dict[str, float] = {}
_known_cameras: set[str] = set()


def build_central_camera_id(server_id: str, local_camera_id: str) -> str:
    return f"{server_id}{CAMERA_ID_SEPARATOR}{local_camera_id}"


def get_external_camera_id(camera_id: str) -> str:
    if CAMERA_ID_SEPARATOR not in camera_id:
        return camera_id
    return camera_id.split(CAMERA_ID_SEPARATOR, 1)[1]


class IngestionService:

    @staticmethod
    async def process_frames(
        frames: List[FrameData],
        server_id: str,
        db: AsyncSession,
    ) -> tuple[int, int]:
        metrics.record_frame_received()
        frames_saved = 0
        db_dirty = False

        cameras_to_check: dict[str, FrameData] = {}

        for frame_data in frames:
            try:
                central_camera_id = build_central_camera_id(server_id, frame_data.camera_id)

                import base64 as _b64
                raw_b64 = frame_data.frame_base64.split(",", 1)[-1]
                jpeg_bytes = _b64.b64decode(raw_b64, validate=True)

                live_frame_store.set_latest_raw(
                    camera_id=central_camera_id,
                    server_id=server_id,
                    jpeg_bytes=jpeg_bytes,
                    timestamp=frame_data.timestamp,
                    width=frame_data.width,
                    height=frame_data.height,
                )

                await ws_hub.broadcast_frame_update(
                    {
                        "camera_id": central_camera_id,
                        "external_camera_id": frame_data.camera_id,
                        "server_id": server_id,
                        "timestamp": frame_data.timestamp,
                        "frame_base64": frame_data.frame_base64,
                        "width": frame_data.width,
                        "height": frame_data.height,
                    },
                    central_camera_id,
                )
                frames_saved += 1

                ai_pipeline.feed_frame(
                    central_camera_id,
                    jpeg_bytes,
                    frame_data.timestamp,
                    frame_data.width,
                    frame_data.height,
                )

                should_touch = (
                    central_camera_id not in _known_cameras
                    or frame_data.timestamp
                    - _last_camera_touch_by_camera.get(central_camera_id, 0)
                    >= CAMERA_METADATA_TOUCH_SECONDS
                )
                if should_touch:
                    cameras_to_check[central_camera_id] = frame_data

                last_saved_at = _last_saved_frame_by_camera.get(central_camera_id, 0)
                if frame_data.timestamp - last_saved_at >= FRAME_METADATA_SAMPLE_SECONDS:
                    db.add(Frame(
                        id=str(uuid.uuid4()),
                        camera_id=central_camera_id,
                        server_local_id=server_id,
                        timestamp=datetime.fromtimestamp(frame_data.timestamp, timezone.utc),
                        width=frame_data.width,
                        height=frame_data.height,
                        s3_path=f"frames/{server_id}/{central_camera_id}/{uuid.uuid4()}.jpg",
                        processed=False,
                    ))
                    db_dirty = True
                    _last_saved_frame_by_camera[central_camera_id] = frame_data.timestamp

            except Exception as e:
                log.error("Error procesando frame: %s", e)
                continue

        if cameras_to_check:
            from sqlalchemy import select

            existing_ids = set()
            if _known_cameras & cameras_to_check.keys():
                pass

            stmt = select(Camera).where(Camera.id.in_(list(cameras_to_check.keys())))
            result = await db.execute(stmt)
            existing = {c.id: c for c in result.scalars().all()}

            for cam_id, fd in cameras_to_check.items():
                camera = existing.get(cam_id)
                if not camera:
                    db.add(Camera(
                        id=cam_id,
                        name=f"Camera {fd.camera_id}",
                        server_local_id=server_id,
                        status="online",
                    ))
                    db_dirty = True
                elif camera.status != "online":
                    camera.status = "online"
                    db_dirty = True

                _known_cameras.add(cam_id)
                _last_camera_touch_by_camera[cam_id] = fd.timestamp

        if db_dirty:
            await db.commit()
            metrics.record_frame_processed(100)
            await IngestionService.invalidate_cameras_cache(server_id)

        return len(frames), frames_saved

    @staticmethod
    async def get_recent_alerts(
        db: AsyncSession,
        limit: int = 50,
        use_cache: bool = True,
    ) -> list[dict]:
        from repositories import AlertRepository

        cache = get_cache_manager()

        if use_cache:
            cached = await cache.get_alerts_cache(limit)
            if cached:
                return cached

        repo = AlertRepository(db)
        alerts = await repo.get_recent(limit)

        alerts_data = [
            {
                "id": a.id,
                "camera_id": a.camera_id,
                "external_camera_id": get_external_camera_id(a.camera_id),
                "alert_type": a.alert_type,
                "confidence": a.confidence,
                "severity": a.severity,
                "description": a.description,
                "created_at": a.created_at.isoformat(),
                "acknowledged": a.acknowledged,
            }
            for a in alerts
        ]

        if use_cache:
            await cache.set_alerts_cache(alerts_data, limit)

        return alerts_data

    @staticmethod
    async def get_cameras_by_server(
        server_id: str,
        db: AsyncSession,
        use_cache: bool = True,
    ) -> list[dict]:
        from repositories import CameraRepository

        cache = get_cache_manager()

        if use_cache:
            cached = await cache.get_cameras_cache(server_id)
            if cached:
                return cached

        repo = CameraRepository(db)
        cameras = await repo.get_by_server(server_id)

        cameras_data = [
            {
                "id": c.id,
                "external_id": get_external_camera_id(c.id),
                "name": c.name,
                "server_id": c.server_local_id,
                "status": c.status,
                "fps": c.fps,
                "resolution": c.resolution,
                "location": c.location or "",
            }
            for c in cameras
        ]

        if use_cache:
            await cache.set_cameras_cache(server_id, cameras_data)

        return cameras_data

    @staticmethod
    async def invalidate_alerts_cache() -> None:
        try:
            cache = get_cache_manager()
            for limit in [10, 50, 100]:
                await cache.delete(f"alerts:recent:{limit}")
        except RuntimeError:
            pass

    @staticmethod
    async def invalidate_cameras_cache(server_id: str) -> None:
        try:
            cache = get_cache_manager()
            await cache.delete(f"cameras:{server_id}")
        except RuntimeError:
            pass
