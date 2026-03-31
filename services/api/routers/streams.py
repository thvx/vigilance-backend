"""
services/api/routers/streams.py
────────────────────────────────
Video streaming endpoints for HLS, WebRTC, and RTMP streams.
  GET  /api/streams/{camera_id}/hls        — HLS stream URL
  POST /api/streams/mobile/register        — Register mobile camera
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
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
    device_id: str
    device_name: str
    location: Optional[dict] = None  # { lat, lng }


class MobileCameraRegisterResponse(BaseModel):
    camera_id: str
    signaling_token: str
    signaling_server: str
    rtmp_url: Optional[str] = None


# ── Endpoints ─────────────────────────────────────────────────────
@router.get("/{camera_id}/hls", response_model=HLSStreamResponse)
async def get_hls_stream(
    camera_id: str,
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
):
    """
    Returns HLS playlist URL for camera stream.
    Stream is served by MediaMTX relay or through nginx.
    """
    cam = request.app.state.cameras.get(camera_id)
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found")

    # Check camera status in Redis
    redis = request.app.state.redis
    status_data = await redis.client.hgetall(f"camera:status:{camera_id}")
    status = status_data.get("status", "unknown")

    # HLS URL served by MediaMTX (via nginx reverse proxy)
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


@router.post("/mobile/register", response_model=MobileCameraRegisterResponse)
async def register_mobile_camera(
    request: Request,
    body: MobileCameraRegisterRequest,
    _user: CurrentUser = Depends(get_current_user),
):
    """
    Register a mobile camera device for streaming.
    Returns signaling server info and RTMP ingest URL.

    Usage:
      1. Mobile app POSTs device info (device_id, device_name, location)
      2. Backend returns RTMP URL and signaling token
      3. Mobile app starts streaming to RTMP URL
      4. Backend transcodes RTMP → HLS
      5. Frontend consumes HLS URL from /api/streams/{camera_id}/hls
    """
    # Generate unique camera ID from device_id
    camera_id = f"mobile_{body.device_id}"

    # Generate signaling token (in production: use JWT with exp)
    import time
    import secrets
    signaling_token = secrets.token_urlsafe(32)

    # Store device info in Redis (TTL 24h for mobile device registry)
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

    # Return signaling info
    return MobileCameraRegisterResponse(
        camera_id=camera_id,
        signaling_token=signaling_token,
        signaling_server='ws://localhost/ws/signaling',  # WebRTC signaling
        rtmp_url=f"rtmp://localhost/live/{camera_id}",    # RTMP ingest
    )
