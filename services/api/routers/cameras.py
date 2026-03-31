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


@router.get("", response_model=list[CameraOut])
async def list_cameras(request: Request):
    """List all cameras with their current status."""
    cameras = list(request.app.state.cameras.values())
    redis   = request.app.state.redis

    result = []
    for cam in cameras:
        # Pull latest status from Redis cache
        status_key = f"camera:status:{cam['id']}"
        cached = await redis.client.hgetall(status_key)
        result.append(CameraOut(
            **cam,
            status=cached.get("status", "unknown"),
            fps=float(cached.get("fps", 0)),
            latency_ms=float(cached.get("latency_ms", 0)),
        ))
    return result


@router.get("/{camera_id}", response_model=CameraOut)
async def get_camera(
    camera_id: str,
    request: Request,
):
    """Get a specific camera by ID with its current status."""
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
