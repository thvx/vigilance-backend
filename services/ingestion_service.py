"""
backend_external/services/ingestion_service.py
─────────────────────────────────────────────────────────
Lógica de ingesta de frames (sin duplicar routers)
Responsable de almacenamiento, procesamiento, caché
"""

import logging
import base64
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from models import Frame, Camera, ServerLocal, Alert
from core.schemas import FrameData
from core.cache import get_cache_manager
from core.metrics import metrics

log = logging.getLogger("ingestion_service")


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
        
        for frame_data in frames:
            try:
                # Verificar que cámara existe
                camera = await db.get(Camera, frame_data.camera_id)
                if not camera:
                    log.warning(f"Cámara {frame_data.camera_id} no existe")
                    continue
                
                # Crear registro de frame
                frame = Frame(
                    id=str(uuid.uuid4()),
                    camera_id=frame_data.camera_id,
                    server_local_id=server_id,
                    timestamp=datetime.fromtimestamp(frame_data.timestamp, tz=timezone.utc),
                    width=frame_data.width,
                    height=frame_data.height,
                    s3_path=f"frames/{server_id}/{frame_data.camera_id}/{uuid.uuid4()}.jpg",
                    processed=False
                )
                
                db.add(frame)
                frames_saved += 1
                
                # Aquí se podría disparar procesamiento con AI asincronamente
                # await process_frame_with_ai.delay(frame.id, frame_data.frame_base64)
                
            except Exception as e:
                log.error(f"Error procesando frame: {e}")
                continue
        
        # Commit una sola vez
        if frames_saved > 0:
            await db.commit()
            metrics.record_frame_processed((frames_saved / len(frames)) * 100)
        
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
                "name": c.name,
                "status": c.status,
                "fps": c.fps,
                "resolution": c.resolution,
                "location": getattr(c, "location", "Unknown")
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
        cache = get_cache_manager()
        # Invalidar todos los caches de alertas
        for limit in [10, 50, 100]:
            await cache.delete(f"alerts:recent:{limit}")
        log.debug("Cache de alertas invalidado")
