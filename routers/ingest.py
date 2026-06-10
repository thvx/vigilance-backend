"""
Router para recibir frames del servidor local

Endpoint: POST /api/v1/ingest/frames
Autenticación: Bearer Token
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models import ServerLocal
from auth import verify_local_server_token
from core.schemas import IngestFramesRequest
from services.ingestion_service import IngestionService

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
        frames_count = len(request.frames)
        
        # Verificar que servidor local existe (sin commit)
        server_local = await db.get(ServerLocal, request.server_id)
        if not server_local:
            server_local = ServerLocal(
                id=request.server_id,
                name=request.server_id,
                status="online"
            )
            db.add(server_local)
            await db.flush()  # Flush sin commit para rapidez

        # Procesar frames usando servicio
        received, saved = await IngestionService.process_frames(
            request.frames,
            request.server_id,
            db
        )

        log.info(f"✓ {saved}/{received} frames procesados de {request.server_id}")

        # Respuesta rápida al servidor local
        return {
            "status": "success",
            "frames_received": received,
            "frames_saved": saved,
            "server_id": request.server_id,
            "latency_ms": 0  # El servidor local medirá latencia total
        }

    except Exception as e:
        await db.rollback()
        log.error(f"Error en ingest_frames: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )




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
