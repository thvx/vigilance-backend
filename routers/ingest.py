"""
/api/v1/ingest — receives data from local servers.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from auth import verify_local_server_token
from core.dependencies import get_alert_repo
from core.schemas import IngestFramesRequest
from database import get_db
from repositories import AlertRepository
from repositories.server_repo import ServerRepository
from repositories.camera_repo import CameraRepository
from services.alert_service import AlertService
from services.ingestion_service import IngestionService, build_central_camera_id
from core.metrics import metrics

log = logging.getLogger("ingest")
router = APIRouter()


@router.post("/frames")
async def ingest_frames(
    request: IngestFramesRequest,
    db: AsyncSession = Depends(get_db),
    server_id: str = Depends(verify_local_server_token),
):
    if request.server_id != server_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="server_id no coincide con el token autenticado",
        )

    server_repo = ServerRepository(db)
    await server_repo.ensure_exists(server_id)

    received, saved = await IngestionService.process_frames(request.frames, server_id, db)
    log.info("%s/%s frames procesados de %s", saved, received, server_id)

    return {
        "status": "success",
        "frames_received": received,
        "frames_saved": saved,
        "server_id": server_id,
        "latency_ms": 0,
    }


@router.post("/alerts")
async def ingest_alert(
    alert_data: dict = Body(...),
    db: AsyncSession = Depends(get_db),
    server_id: str = Depends(verify_local_server_token),
):
    payload_server_id = alert_data.get("server_id")
    if payload_server_id and payload_server_id != server_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="server_id no coincide con el token autenticado",
        )

    local_camera_id = alert_data.get("camera_id")
    if not local_camera_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="camera_id es obligatorio",
        )

    central_camera_id = build_central_camera_id(server_id, local_camera_id)

    camera_repo = CameraRepository(db)
    camera = await camera_repo.get_by_id(central_camera_id)
    if not camera:
        await camera_repo.upsert(
            central_camera_id,
            defaults={"name": local_camera_id, "server_local_id": server_id, "status": "online"},
        )
        await camera_repo.flush()

    alert_type = (
        alert_data.get("alert_type")
        or alert_data.get("crime_type")
        or alert_data.get("prediction")
        or "unknown"
    )

    alert_repo = AlertRepository(db)
    alert_id = await AlertService.create_alert(
        alert_repo,
        camera_id=central_camera_id,
        alert_type=alert_type,
        confidence=float(alert_data.get("confidence", 0)),
        severity=alert_data.get("severity", "medium"),
        description=alert_data.get("description", ""),
        metadata=alert_data,
    )

    if not alert_id:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No se pudo registrar alerta",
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
    server_id: str = Depends(verify_local_server_token),
):
    from datetime import datetime, timezone

    return {
        "status": "ok",
        "server_id": server_id,
        **metrics.get_stats(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
