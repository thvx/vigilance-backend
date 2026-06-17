"""
backend_external/services/ingestion_service.py
─────────────────────────────────────────────────────────
Lógica de ingesta de frames (sin duplicar routers)
Responsable de almacenamiento, procesamiento, caché
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import defer

from models import Frame, Camera, ServerLocal, Alert
from core.schemas import FrameData
from core.cache import get_cache_manager
from core.metrics import metrics
from services.live_frame_store import live_frame_store
from websocket_hub import ws_hub

log = logging.getLogger("ingestion_service")

CAMERA_ID_SEPARATOR = ":"
FRAME_METADATA_SAMPLE_SECONDS = 1.0
CAMERA_METADATA_TOUCH_SECONDS = 5.0
_last_saved_frame_by_camera: dict[str, float] = {}
_last_camera_touch_by_camera: dict[str, float] = {}
_known_cameras: set[str] = set()


def build_central_camera_id(server_id: str, local_camera_id: str) -> str:
    """Crear un id único en el backend sin exponer datos sensibles locales."""
    return f"{server_id}{CAMERA_ID_SEPARATOR}{local_camera_id}"


def get_external_camera_id(camera_id: str) -> str:
    """Obtener el id de cámara tal como lo reporta el servidor local."""
    if CAMERA_ID_SEPARATOR not in camera_id:
        return camera_id
    return camera_id.split(CAMERA_ID_SEPARATOR, 1)[1]


class IngestionService:
    """Servicio de ingesta de frames"""
    
    @staticmethod
    async def process_frames(
        frames: List[FrameData],
        server_id: str,
        db: AsyncSession
    ) -> tuple[int, int]:
        """
        Procesar batch de frames
        
        Retorna: (frames_received, frames_saved)
        """
        metrics.record_frame_received()
        frames_saved = 0
        frames_persisted = 0
        db_dirty = False
        
        for frame_data in frames:
            try:
                central_camera_id = build_central_camera_id(
                    server_id,
                    frame_data.camera_id
                )
                live_frame_store.set_latest(
                    camera_id=central_camera_id,
                    server_id=server_id,
                    frame_base64=frame_data.frame_base64,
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

                should_touch_camera = (
                    central_camera_id not in _known_cameras or
                    frame_data.timestamp - _last_camera_touch_by_camera.get(
                        central_camera_id,
                        0,
                    ) >= CAMERA_METADATA_TOUCH_SECONDS
                )

                if should_touch_camera:
                    stmt = select(Camera).where(Camera.id == central_camera_id)
                    result = await db.execute(stmt)
                    camera = result.scalar_one_or_none()

                    if not camera:
                        camera = Camera(
                            id=central_camera_id,
                            name=frame_data.camera_name, # Use human-readable name
                            server_local_id=server_id,
                            fps=frame_data.fps, # Set fps
                            resolution=frame_data.resolution, # Set resolution
                            location=frame_data.location, # Set location
                            status="online"
                        )
                        db.add(camera)
                    else:
                        camera.status = "online"
                        camera.name = frame_data.camera_name # Update name
                        camera.fps = frame_data.fps # Update fps
                        camera.resolution = frame_data.resolution # Update resolution
                        camera.location = frame_data.location # Update location

                    _known_cameras.add(central_camera_id)
                    _last_camera_touch_by_camera[central_camera_id] = frame_data.timestamp
                    db_dirty = True
                
                # Para video fluido no se persiste cada frame: eso saturaria DB
                # a 5-30 FPS. Se guarda una muestra por camara para historico.
                last_saved_at = _last_saved_frame_by_camera.get(
                    central_camera_id,
                    0,
                )
                if frame_data.timestamp - last_saved_at >= FRAME_METADATA_SAMPLE_SECONDS:
                    frame = Frame(
                        id=str(uuid.uuid4()),
                        camera_id=central_camera_id,
                        server_local_id=server_id,
                        # Mantenemos el timestamp como aware UTC para consistencia
                        timestamp=datetime.fromtimestamp(frame_data.timestamp, timezone.utc),
                        width=frame_data.width,
                        height=frame_data.height,
                        s3_path=f"frames/{server_id}/{central_camera_id}/{uuid.uuid4()}.jpg",
                        processed=False
                    )

                    db.add(frame)
                    frames_persisted += 1
                    db_dirty = True
                    _last_saved_frame_by_camera[central_camera_id] = frame_data.timestamp
                
                # Aquí se podría disparar procesamiento con AI asincronamente
                # await process_frame_with_ai.delay(frame.id, frame_data.frame_base64)
                
            except Exception as e:
                log.error(f"Error procesando frame: {e}")
                continue
        
        # Commit una sola vez
        if db_dirty:
            await db.commit()
            metrics.record_frame_processed(100)
            await IngestionService.invalidate_cameras_cache(server_id)
        
        return len(frames), frames_saved
    
    @staticmethod
    async def get_recent_alerts(
        db: AsyncSession,
        limit: int = 50,
        use_cache: bool = True
    ) -> List[dict]:
        """
        Obtener alertas recientes
        Usa caché para reducir latencia
        """
        cache = get_cache_manager()
        
        # Intentar desde caché
        if use_cache:
            cached = await cache.get_alerts_cache(limit)
            if cached:
                log.debug(f"Alertas obtenidas desde cache")
                return cached
        
        # Si no está en cache, obtener de DB
        query = select(Alert).order_by(Alert.created_at.desc()).limit(limit)
        result = await db.execute(query)
        alerts = result.scalars().all()
        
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
                "acknowledged": a.acknowledged
            }
            for a in alerts
        ]
        
        # Cachear
        if use_cache:
            await cache.set_alerts_cache(alerts_data, limit)
        
        return alerts_data
    
    @staticmethod
    async def get_cameras_by_server(
        server_id: str,
        db: AsyncSession,
        use_cache: bool = True
    ) -> List[dict]:
        """
        Obtener cámaras de un servidor
        Usa caché para reducir latencia
        """
        cache = get_cache_manager()
        
        # Intentar desde caché
        if use_cache:
            cached = await cache.get_cameras_cache(server_id)
            if cached:
                log.debug(f"Cámaras para {server_id} obtenidas desde cache")
                return cached
        
        # Si no está en cache, obtener de DB
        query = select(Camera).where(Camera.server_local_id == server_id)
        result = await db.execute(query)
        cameras = result.scalars().all()
        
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
        
        # Cachear
        if use_cache:
            await cache.set_cameras_cache(server_id, cameras_data)
        
        return cameras_data
    
    @staticmethod
    async def invalidate_alerts_cache():
        """Invalidar cache de alertas después de generar una nueva"""
        try:
            cache = get_cache_manager()
            # Invalidar todos los caches de alertas
            for limit in [10, 50, 100]:
                await cache.delete(f"alerts:recent:{limit}")
            log.debug("Cache de alertas invalidado")
        except RuntimeError:
            log.debug("Cache no inicializado; se omite invalidación de alertas")

    @staticmethod
    async def invalidate_cameras_cache(server_id: str):
        """Invalidar cache de cámaras de un servidor local."""
        try:
            cache = get_cache_manager()
            await cache.delete(f"cameras:{server_id}")
            log.debug(f"Cache de cámaras invalidado para {server_id}")
        except RuntimeError:
            log.debug("Cache no inicializado; se omite invalidación de cámaras")
