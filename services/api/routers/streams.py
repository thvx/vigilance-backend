"""
services/api/routers/streams.py
────────────────────────────────
Video streaming endpoints for HLS, WebRTC, and RTMP streams.
  GET  /api/streams/{camera_id}/hls        — HLS stream URL
  POST /api/streams/mobile/register        — Register mobile camera
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from typing import Optional

from routers.auth import CurrentUser, get_current_user

router = APIRouter()


# ── Request/Response schemas ──────────────────────────────────────
class HLSStreamResponse(BaseModel):
    url: str
    type: str = "hls"
    camera_id: str
    status: str = "available"


class MobileCameraRegisterRequest(BaseModel):
    device_id:  str = Field(..., description="ID único del dispositivo móvil")
    device_name: str = Field(..., description="Nombre descriptivo de la patrulla/dispositivo")
    location:   Optional[dict] = Field(None, description="Coordenadas GPS: {lat, lng}")


class MobileCameraRegisterResponse(BaseModel):
    camera_id: str
    signaling_token: str
    signaling_server: str
    rtmp_url: Optional[str] = None


# ── Endpoints ─────────────────────────────────────────────────────
@router.get("/{camera_id}/hls", response_model=HLSStreamResponse, summary="Obtener URL del stream HLS")
async def get_hls_stream(
    camera_id: str,
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
):
    """Retorna URL del stream HLS para una cámara, servido por MediaMTX. Retorna 503 si la cámara está offline."""
    cam = request.app.state.cameras.get(camera_id)
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found")

    redis = request.app.state.redis
    status_data = await redis.client.hgetall(f"camera:status:{camera_id}")
    status = status_data.get("status", "unknown")

    hls_url = f"/hls/{camera_id}/index.m3u8"

    if status == "offline":
        raise HTTPException(
            status_code=503,
            detail="Camera is currently offline"
        )

    return HLSStreamResponse(
        url=hls_url,
        camera_id=camera_id,
        status=status,
    )


@router.post("/mobile/register", response_model=MobileCameraRegisterResponse, summary="Registrar cámara móvil")
async def register_mobile_camera(
    request: Request,
    body: MobileCameraRegisterRequest,
    _user: CurrentUser = Depends(get_current_user),
):
    """Registra un dispositivo móvil para streaming. Retorna RTMP URL y token para transmisión. La cámara se registra con TTL de 24h."""
    camera_id = f"mobile_{body.device_id}"

    import time
    import secrets
    signaling_token = secrets.token_urlsafe(32)

    await request.app.state.redis.client.hset(
        f"mobile:device:{camera_id}",
        mapping={
            "device_id": body.device_id,
            "device_name": body.device_name,
            "lat": str(body.location["lat"]) if body.location else "0",
            "lng": str(body.location["lng"]) if body.location else "0",
            "registered_at": str(int(time.time())),
            "token": signaling_token,
        }
    )
    await request.app.state.redis.client.expire(f"mobile:device:{camera_id}", 86400)

    return MobileCameraRegisterResponse(
        camera_id=camera_id,
        signaling_token=signaling_token,
        signaling_server='ws://localhost/ws/signaling',
        rtmp_url=f"rtmp://localhost/live/{camera_id}",
    )
