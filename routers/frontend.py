"""
/api/* — compatibility routes for vigilance-frontend.

Uses the same repositories/services as v1 routes but formats
output to match the frontend's expected payload shape.
"""

from __future__ import annotations

import math
import re

from fastapi import APIRouter, Depends, HTTPException, Response, status

from auth import require_any_authenticated, require_operator
from core.dependencies import get_alert_repo, get_camera_repo
from repositories import AlertRepository, CameraRepository
from services.camera_service import CameraService
from services.ingestion_service import get_external_camera_id
from services.live_frame_store import live_frame_store
from models import Alert, Camera

router = APIRouter(dependencies=[Depends(require_any_authenticated)])


# ── Payload formatters ────────────────────────────────────────────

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
    from core.metrics import metrics

    lat, lng = _coordinates(camera.location)
    external_id = get_external_camera_id(camera.id)
    return {
        "id": camera.id,
        "external_id": external_id,
        "name": camera.name,
        "location": camera.location or "",
        "zone": camera.server_local_id or "",
        "model": camera.server_local_id or "",
        "ip": "",
        "hls_url": None,
        "lat": lat,
        "lng": lng,
        "status": camera.status,
        "fps": camera.fps,
        "resolution": camera.resolution,
        "latency_ms": round(metrics.get_avg_latency_ms(), 1),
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
        "thumbnail_url": getattr(alert, "thumbnail_url", None),
        "clip_url": getattr(alert, "clip_url", None),
        "pa_triggered": alert.severity in {"high", "critical"},
        "related_cameras": [],
        "validation_status": "confirmed" if alert.acknowledged else "pending",
        "validated_by": None,
        "validated_at": alert.created_at.isoformat() if alert.acknowledged else None,
    }


def _haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))


# ── Cameras ───────────────────────────────────────────────────────

@router.get("/cameras")
async def get_cameras(camera_repo: CameraRepository = Depends(get_camera_repo)):
    cameras = await camera_repo.get_all()
    return [_camera_payload(c) for c in cameras]


@router.get("/cameras/{camera_id}/snapshot.jpg")
async def get_camera_snapshot(camera_id: str):
    frame = live_frame_store.get_latest(camera_id)
    if not frame:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Snapshot no disponible todavia")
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


@router.get("/cameras/{camera_id}/nearest")
async def get_nearest_cameras(
    camera_id: str,
    count: int = 3,
    camera_repo: CameraRepository = Depends(get_camera_repo),
):
    target = await camera_repo.get_by_id(camera_id)
    if not target:
        raise HTTPException(status_code=404, detail="Camara no encontrada")

    target_lat, target_lng = _coordinates(target.location)
    all_cameras = await camera_repo.get_all()

    distances = []
    for cam in all_cameras:
        if cam.id == camera_id:
            continue
        clat, clng = _coordinates(cam.location)
        if clat == 0.0 and clng == 0.0:
            continue
        dist = _haversine(target_lat, target_lng, clat, clng)
        distances.append((cam, dist))

    distances.sort(key=lambda x: x[1])
    nearest = distances[:count]

    return [
        {**_camera_payload(cam), "distance_m": round(dist, 1)}
        for cam, dist in nearest
    ]


@router.get("/cameras/{camera_id}")
async def get_camera(camera_id: str, camera_repo: CameraRepository = Depends(get_camera_repo)):
    camera = await camera_repo.get_by_id(camera_id)
    if not camera:
        raise HTTPException(status_code=404, detail="Camara no encontrada")
    return _camera_payload(camera)


# ── Alerts ────────────────────────────────────────────────────────

@router.get("/alerts/active")
async def get_active_alerts(alert_repo: AlertRepository = Depends(get_alert_repo)):
    alerts = await alert_repo.get_active(limit=50)
    return [_alert_payload(a) for a in alerts]


@router.get("/alerts")
async def list_alerts(
    search: str | None = None,
    page: int = 1,
    page_size: int = 50,
    alert_repo: AlertRepository = Depends(get_alert_repo),
):
    items, total = await alert_repo.get_paginated(
        page=page, page_size=page_size, search=search,
    )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_alert_payload(a) for a in items],
    }


@router.get("/alerts/{alert_id}")
async def get_alert(alert_id: str, alert_repo: AlertRepository = Depends(get_alert_repo)):
    alert = await alert_repo.get_by_id(alert_id, load_camera=True)
    if not alert:
        raise HTTPException(status_code=404, detail="Alerta no encontrada")
    return _alert_payload(alert)


@router.patch("/alerts/{alert_id}/validate")
async def validate_alert(
    alert_id: str,
    payload: dict,
    alert_repo: AlertRepository = Depends(get_alert_repo),
):
    value = payload.get("status") == "confirmed"
    alert = await alert_repo.set_acknowledged(alert_id, value)
    if not alert:
        raise HTTPException(status_code=404, detail="Alerta no encontrada")
    return _alert_payload(alert)


# ── Records ───────────────────────────────────────────────────────

@router.get("/records")
async def list_records(
    search: str | None = None,
    crime_type: str | None = None,
    validation: str | None = None,
    page: int = 1,
    page_size: int = 100,
    alert_repo: AlertRepository = Depends(get_alert_repo),
):
    acknowledged = None
    if validation == "confirmed":
        acknowledged = True
    elif validation == "pending":
        acknowledged = False

    items, total = await alert_repo.get_paginated(
        page=page,
        page_size=page_size,
        search=search,
        alert_type=crime_type,
        acknowledged=acknowledged,
    )
    return {
        "data": [_alert_payload(a) for a in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/records/{record_id}")
async def get_record(record_id: str, alert_repo: AlertRepository = Depends(get_alert_repo)):
    alert = await alert_repo.get_by_id(record_id, load_camera=True)
    if not alert:
        raise HTTPException(status_code=404, detail="Registro no encontrado")
    return _alert_payload(alert)


@router.get("/records/{record_id}/clip")
async def get_record_clip(record_id: str):
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip no disponible en backend central")


# ── Metrics ───────────────────────────────────────────────────────

@router.get("/metrics/system")
async def get_system_metrics(
    camera_repo: CameraRepository = Depends(get_camera_repo),
    alert_repo: AlertRepository = Depends(get_alert_repo),
):
    return await CameraService.get_system_metrics(camera_repo, alert_repo)


@router.get("/metrics/cameras")
async def get_camera_metrics(camera_repo: CameraRepository = Depends(get_camera_repo)):
    cameras = await camera_repo.get_all()
    payloads = [_camera_payload(c) for c in cameras]
    return {"cameras": payloads, "total": len(payloads)}


# ── Stubs ─────────────────────────────────────────────────────────

@router.get("/streams/{camera_id}/hls")
@router.get("/streams/genetec/{camera_id}/hls")
@router.get("/streams/mobile/{camera_id}/hls")
async def get_stream(camera_id: str):
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Streaming directo no disponible en backend central")


@router.get("/export/alerts/excel")
@router.get("/export/records/excel")
async def export_not_available():
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/export/alerts/{alert_id}/zip")
@router.get("/export/records/{record_id}/zip")
async def export_zip_not_available():
    return Response(status_code=status.HTTP_204_NO_CONTENT)
