"""
Rutas de compatibilidad para vigilance-frontend.

El frontend actual consume /api/* y espera respuestas planas. Las rutas /api/v1/*
se mantienen para integraciones externas como local_server.
"""

from __future__ import annotations

import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from database import get_db
from models import Alert, Camera
from services.ingestion_service import get_external_camera_id
from services.live_frame_store import live_frame_store

router = APIRouter()


def _dms_to_decimal(value: str) -> float:
    match = re.search(r"(\d+)°(\d+)'([\d.]+)''([NSEW])", value)
    if not match:
        return 0.0
    degrees, minutes, seconds, direction = match.groups()
    decimal = float(degrees) + float(minutes) / 60 + float(seconds) / 3600
    if direction in {"S", "W"}:
        decimal *= -1
    return decimal


def _coordinates(location: str | None) -> tuple[float, float]:
    if not location:
        return 0.0, 0.0
    parts = location.split()
    if len(parts) < 2:
        return 0.0, 0.0
    return _dms_to_decimal(parts[0]), _dms_to_decimal(parts[1])


def _camera_payload(camera: Camera) -> dict:
    lat, lng = _coordinates(camera.location)
    external_id = get_external_camera_id(camera.id)
    return {
        "id": camera.id,
        "external_id": external_id,
        "name": camera.name,
        "location": camera.location or "",
        "zone": camera.server_local_id,
        "model": "local_server",
        "ip": "",
        "hls_url": f"/api/streams/{camera.id}/hls",
        "lat": lat,
        "lng": lng,
        "status": camera.status,
        "fps": camera.fps,
        "resolution": camera.resolution,
        "latency_ms": 0,
    }


def _alert_payload(alert: Alert) -> dict:
    camera = alert.camera
    camera_name = camera.name if camera else get_external_camera_id(alert.camera_id)
    location = camera.location if camera and camera.location else ""
    return {
        "id": alert.id,
        "camera_id": alert.camera_id,
        "external_camera_id": get_external_camera_id(alert.camera_id),
        "camera_name": camera_name,
        "location": location,
        "crime_type": alert.alert_type,
        "severity": alert.severity,
        "confidence": alert.confidence,
        "timestamp": alert.created_at.isoformat(),
        "thumbnail_url": None,
        "clip_url": None,
        "pa_triggered": alert.severity in {"high", "critical"},
        "related_cameras": [],
        "validation_status": "confirmed" if alert.acknowledged else "pending",
        "validated_by": None,
        "validated_at": alert.created_at.isoformat() if alert.acknowledged else None,
    }


@router.get("/cameras")
async def get_cameras(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Camera).order_by(Camera.id))
    return [_camera_payload(camera) for camera in result.scalars().all()]


@router.get("/cameras/{camera_id}/snapshot.jpg")
async def get_camera_snapshot(camera_id: str):
    frame = live_frame_store.get_latest(camera_id)
    if not frame:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Snapshot no disponible todavia"
        )

    return Response(
        content=frame.jpeg_bytes,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store, max-age=0",
            "X-Frame-Timestamp": frame.timestamp.isoformat(),
            "X-Frame-Width": str(frame.width),
            "X-Frame-Height": str(frame.height),
        },
    )


@router.get("/cameras/{camera_id}")
async def get_camera(camera_id: str, db: AsyncSession = Depends(get_db)):
    camera = await db.get(Camera, camera_id)
    if not camera:
        raise HTTPException(status_code=404, detail="Cámara no encontrada")
    return _camera_payload(camera)


@router.get("/alerts/active")
async def get_active_alerts(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Alert)
        .options(selectinload(Alert.camera))
        .where(Alert.acknowledged.is_(False))
        .order_by(Alert.created_at.desc())
        .limit(50)
    )
    return [_alert_payload(alert) for alert in result.scalars().all()]


@router.get("/alerts")
async def list_alerts(
    search: str | None = None,
    page: int = 1,
    page_size: int = 50,
    db: AsyncSession = Depends(get_db),
):
    query = select(Alert).options(selectinload(Alert.camera)).order_by(Alert.created_at.desc())
    if search:
        query = query.where(Alert.description.ilike(f"%{search}%"))

    result = await db.execute(query.limit(page_size).offset((page - 1) * page_size))
    items = [_alert_payload(alert) for alert in result.scalars().all()]

    total_result = await db.execute(select(func.count()).select_from(query.subquery()))
    return {
        "total": total_result.scalar_one(),
        "page": page,
        "page_size": page_size,
        "items": items,
    }


@router.get("/alerts/{alert_id}")
async def get_alert(alert_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Alert)
        .options(selectinload(Alert.camera))
        .where(Alert.id == alert_id)
    )
    alert = result.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=404, detail="Alerta no encontrada")
    return _alert_payload(alert)


@router.patch("/alerts/{alert_id}/validate")
async def validate_alert(alert_id: str, payload: dict, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Alert)
        .options(selectinload(Alert.camera))
        .where(Alert.id == alert_id)
    )
    alert = result.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=404, detail="Alerta no encontrada")
    alert.acknowledged = payload.get("status") == "confirmed"
    await db.commit()
    await db.refresh(alert)
    return _alert_payload(alert)


@router.get("/records")
async def list_records(
    search: str | None = None,
    crime_type: str | None = None,
    validation: str | None = None,
    page: int = 1,
    page_size: int = 100,
    db: AsyncSession = Depends(get_db),
):
    query = select(Alert).options(selectinload(Alert.camera)).order_by(Alert.created_at.desc())
    if search:
        query = query.where(Alert.description.ilike(f"%{search}%"))
    if crime_type:
        query = query.where(Alert.alert_type == crime_type)
    if validation == "confirmed":
        query = query.where(Alert.acknowledged.is_(True))
    elif validation == "pending":
        query = query.where(Alert.acknowledged.is_(False))

    result = await db.execute(query.limit(page_size).offset((page - 1) * page_size))
    data = [_alert_payload(alert) for alert in result.scalars().all()]

    total_result = await db.execute(select(func.count()).select_from(query.subquery()))
    return {
        "data": data,
        "total": total_result.scalar_one(),
        "page": page,
        "page_size": page_size,
    }


@router.get("/records/{record_id}")
async def get_record(record_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Alert)
        .options(selectinload(Alert.camera))
        .where(Alert.id == record_id)
    )
    alert = result.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=404, detail="Registro no encontrado")
    return _alert_payload(alert)


@router.get("/records/{record_id}/clip")
async def get_record_clip(record_id: str):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Clip no disponible en backend central"
    )


@router.get("/metrics/system")
async def get_system_metrics(db: AsyncSession = Depends(get_db)):
    total = await db.scalar(select(func.count()).select_from(Camera))
    online = await db.scalar(select(func.count()).select_from(Camera).where(Camera.status == "online"))
    alerts_today = await db.scalar(
        select(func.count())
        .select_from(Alert)
        .where(Alert.created_at >= datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0))
    )
    return {
        "total_cameras": total or 0,
        "online_cameras": online or 0,
        "offline_cameras": (total or 0) - (online or 0),
        "warning_cameras": 0,
        "alerts_today": alerts_today or 0,
        "avg_latency_ms": 0,
        "avg_fps": 15,
        "model_accuracy": 0,
        "uptime_pct": 100,
        "processing_fps": 0,
    }


@router.get("/metrics/cameras")
async def get_camera_metrics(db: AsyncSession = Depends(get_db)):
    cameras = await get_cameras(db)
    return {"cameras": cameras, "total": len(cameras)}


@router.get("/streams/{camera_id}/hls")
@router.get("/streams/genetec/{camera_id}/hls")
@router.get("/streams/mobile/{camera_id}/hls")
async def get_stream(camera_id: str):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Streaming directo no disponible en backend central"
    )


@router.get("/export/alerts/excel")
@router.get("/export/records/excel")
async def export_not_available():
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/export/alerts/{alert_id}/zip")
@router.get("/export/records/{record_id}/zip")
async def export_zip_not_available():
    return Response(status_code=status.HTTP_204_NO_CONTENT)
