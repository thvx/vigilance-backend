"""
Router para recibir frames del servidor local

Endpoint: POST /api/v1/ingest/frames
Autenticación: Bearer Token
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models import Camera, ServerLocal
from auth import verify_local_server_token
from core.schemas import IngestFramesRequest
from services.alert_service import AlertService
from services.ingestion_service import IngestionService
from services.ingestion_service import build_central_camera_id

log = logging.getLogger("ingest")
router = APIRouter()


@router.post("/frames")
async def ingest_frames(
    request: IngestFramesRequest,
    db: AsyncSession = Depends(get_db),
    server_id: str = Depends(verify_local_server_token)
):
    """
    Recibir batch de frames del servidor local
    
    ⚡ Optimizado para baja latencia:
    - Respuesta inmediata al cliente
    - Almacenamiento asincrónico
    - Procesamiento en background
    
    ---
    Headers: Authorization: Bearer <token>
    """
    try:
        if request.server_id != server_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="server_id no coincide con el token autenticado"
            )

        # Verificar que servidor local existe (sin commit)
        server_local = await db.get(ServerLocal, server_id)
        if not server_local:
            server_local = ServerLocal(
                id=server_id,
                name=server_id,
                status="online"
            )
            db.add(server_local)
            await db.flush()  # Flush sin commit para rapidez

        # Procesar frames usando servicio
        received, saved = await IngestionService.process_frames(
            request.frames,
            server_id,
            db
        )

        log.info(f"✓ {saved}/{received} frames procesados de {server_id}")

        # Respuesta rápida al servidor local
        return {
            "status": "success",
            "frames_received": received,
            "frames_saved": saved,
            "server_id": server_id,
            "latency_ms": 0  # El servidor local medirá latencia total
        }

    except HTTPException:
        await db.rollback()
        raise
    except Exception as e:
        await db.rollback()
        log.error(f"Error en ingest_frames: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


@router.post("/alerts")
async def ingest_alert(
    alert_data: dict = Body(...),
    db: AsyncSession = Depends(get_db),
    server_id: str = Depends(verify_local_server_token)
):
    """Recibir alerta generada por un servidor local."""
    payload_server_id = alert_data.get("server_id")
    if payload_server_id and payload_server_id != server_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="server_id no coincide con el token autenticado"
        )

    local_camera_id = alert_data.get("camera_id")
    if not local_camera_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="camera_id es obligatorio"
        )

    central_camera_id = build_central_camera_id(server_id, local_camera_id)
    camera = await db.get(Camera, central_camera_id)
    if not camera:
        db.add(Camera(
            id=central_camera_id,
            name=local_camera_id,
            server_local_id=server_id,
            status="online",
        ))
        await db.flush()

    alert_type = (
        alert_data.get("alert_type")
        or alert_data.get("crime_type")
        or alert_data.get("prediction")
        or "unknown"
    )
    confidence = float(alert_data.get("confidence", 0))
    severity = alert_data.get("severity", "medium")
    description = alert_data.get("description", "")

    alert_id = await AlertService.create_alert(
        camera_id=central_camera_id,
        alert_type=alert_type,
        confidence=confidence,
        severity=severity,
        description=description,
        metadata=alert_data,
        db=db,
    )

    if not alert_id:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No se pudo registrar alerta"
        )

    await IngestionService.invalidate_alerts_cache()
    return {
        "status": "success",
        "alert_id": alert_id,
        "server_id": server_id,
        "camera_id": central_camera_id,
    }




@router.get("/status")
async def ingest_status(
    db: AsyncSession = Depends(get_db),
    server_id: str = Depends(verify_local_server_token)
):
    """
    Estado de ingesta del servidor local
    
    ⚡ Usa caché para respuesta rápida
    """
    try:
        from core.metrics import metrics
        
        stats = metrics.get_stats()
        
        return {
            "status": "ok",
            "server_id": server_id,
            **stats,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        log.error(f"Error en ingest_status: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )
