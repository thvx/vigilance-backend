"""
services/api/routers/metrics.py
────────────────────────────────
System metrics endpoints:
  GET /api/metrics/system    — aggregated dashboard metrics
  GET /api/metrics/cameras   — per-camera metrics
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import text

from routers.auth import CurrentUser, get_current_user

router = APIRouter()


class SystemMetrics(BaseModel):
    total_cameras:    int
    online_cameras:   int
    offline_cameras:  int
    warning_cameras:  int
    alerts_today:     int
    avg_latency_ms:   float
    avg_fps:          float
    model_accuracy:   float     # Ratio of confirmed / (confirmed + false_positive)
    uptime_pct:       float     # System uptime estimate
    processing_fps:   float     # Total FPS across all cameras


class CameraMetricOut(BaseModel):
    camera_id:  str
    fps:        float
    latency_ms: float
    status:     str


@router.get("/system", response_model=SystemMetrics, summary="Métricas agregadas del sistema")
async def system_metrics(
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
):
    """Retorna estadísticas generales: cámaras online, alertas del día, FPS promedio, precisión del modelo, disponibilidad."""
    redis   = request.app.state.redis
    cameras = request.app.state.cameras

    # Pull per-camera status from Redis
    statuses   = []
    fps_values = []
    lat_values = []

    for cam_id in cameras:
        data = await redis.client.hgetall(f"camera:status:{cam_id}")
        status = data.get("status", "offline")
        statuses.append(status)
        if fps := data.get("fps"):
            fps_values.append(float(fps))
        if lat := data.get("latency_ms"):
            lat_values.append(float(lat))

    online  = statuses.count("online")
    offline = statuses.count("offline")
    warning = statuses.count("warning")

    # DB queries
    async with request.app.state.db_session() as session:
        alerts_today = (await session.execute(
            text("SELECT COUNT(*) FROM alerts WHERE timestamp > NOW() - INTERVAL '24 hours'")
        )).scalar() or 0

        acc_row = (await session.execute(text("""
            SELECT
                SUM(CASE WHEN validation_status = 'confirmed'      THEN 1 ELSE 0 END) AS confirmed,
                SUM(CASE WHEN validation_status = 'false_positive' THEN 1 ELSE 0 END) AS fp
            FROM alerts
            WHERE validated_at > NOW() - INTERVAL '7 days'
        """))).fetchone()

    confirmed = acc_row[0] or 0
    fp        = acc_row[1] or 0
    total_val = confirmed + fp
    accuracy  = (confirmed / total_val) if total_val > 0 else 0.95  # Default until data accumulates

    return SystemMetrics(
        total_cameras=len(cameras),
        online_cameras=online,
        offline_cameras=offline,
        warning_cameras=warning,
        alerts_today=int(alerts_today),
        avg_latency_ms=round(sum(lat_values) / len(lat_values), 1) if lat_values else 0.0,
        avg_fps=round(sum(fps_values) / len(fps_values), 1) if fps_values else 0.0,
        model_accuracy=round(accuracy, 4),
        uptime_pct=round(online / len(cameras) * 100, 1) if cameras else 0.0,
        processing_fps=round(sum(fps_values), 1),
    )


@router.get("/cameras", response_model=list[CameraMetricOut], summary="Métricas por cámara")
async def camera_metrics(
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
):
    """Retorna FPS, latencia y estado (online/offline) para cada cámara del sistema."""
    redis   = request.app.state.redis
    cameras = request.app.state.cameras
    result  = []
    for cam_id in cameras:
        data = await redis.client.hgetall(f"camera:status:{cam_id}")
        result.append(CameraMetricOut(
            camera_id=cam_id,
            fps=float(data.get("fps", 0)),
            latency_ms=float(data.get("latency_ms", 0)),
            status=data.get("status", "offline"),
        ))
    return result
