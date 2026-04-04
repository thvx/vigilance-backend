"""
services/api/routers/cameras.py
────────────────────────────────
Camera management endpoints:
  GET  /api/cameras          — list all cameras with live status
  GET  /api/cameras/{id}     — single camera detail
  GET  /api/cameras/{id}/stream — HLS stream URL
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from routers.auth import CurrentUser, get_current_user

router = APIRouter()


class CameraOut(BaseModel):
    """Información de una cámara con su estado en tiempo real."""
    id:         str
    name:       str
    location:   str
    zone:       str
    model:      str
    ip:         str
    hls_url:    str
    rtsp_url:   str
    lat:        float
    lng:        float
    status:     str = "unknown"
    fps:        float = 0.0
    latency_ms: float = 0.0

    class Config:
        json_schema_extra = {
            "example": {
                "id": "CAM001",
                "name": "Entrada Principal",
                "location": "Av. Principal, Centro",
                "zone": "Centro",
                "model": "Hikvision DS-2CD2143G2-I",
                "ip": "192.168.1.100",
                "hls_url": "rtsp://192.168.1.100:554/stream1",
                "rtsp_url": "rtsp://192.168.1.100:554/stream1",
                "lat": 40.4168,
                "lng": -3.7038,
                "status": "online",
                "fps": 30.0,
                "latency_ms": 45.2
            }
        }


@router.get("", response_model=list[CameraOut], summary="Listar todas las cámaras")
async def list_cameras(request: Request):
    """Retorna lista de todas las cámaras configuradas con su estado actual (online/offline), FPS y latencia."""
    cameras = list(request.app.state.cameras.values())
    redis   = request.app.state.redis

    result = []
    for cam in cameras:
        status_key = f"camera:status:{cam['id']}"
        cached = await redis.client.hgetall(status_key)
        result.append(CameraOut(
            **cam,
            status=cached.get("status", "unknown"),
            fps=float(cached.get("fps", 0)),
            latency_ms=float(cached.get("latency_ms", 0)),
        ))
    return result


@router.get("/{camera_id}", response_model=CameraOut, summary="Obtener detalles de una cámara")
async def get_camera(
    camera_id: str,
    request: Request,
):
    """Retorna configuración y estado actual de una cámara específica."""
    cam = request.app.state.cameras.get(camera_id)
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found")

    redis = request.app.state.redis
    cached = await redis.client.hgetall(f"camera:status:{camera_id}")
    return CameraOut(
        **cam,
        status=cached.get("status", "unknown"),
        fps=float(cached.get("fps", 0)),
        latency_ms=float(cached.get("latency_ms", 0)),
    )
