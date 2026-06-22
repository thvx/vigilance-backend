"""
Business logic for camera operations.
"""

from __future__ import annotations

from repositories import AlertRepository, CameraRepository
from services.ingestion_service import get_external_camera_id


class CameraService:

    @staticmethod
    async def get_system_metrics(
        camera_repo: CameraRepository,
        alert_repo: AlertRepository,
    ) -> dict:
        counts = await camera_repo.count_by_status()
        total = sum(counts.values())
        online = counts.get("online", 0)
        alerts_today = await alert_repo.count_today()

        from core.metrics import metrics

        stats = metrics.get_stats()
        uptime_s = stats.get("uptime_seconds", 0)
        uptime_pct = min(100.0, (uptime_s / 86400) * 100) if uptime_s > 0 else 0

        return {
            "total_cameras": total,
            "online_cameras": online,
            "offline_cameras": total - online,
            "warning_cameras": counts.get("warning", 0),
            "alerts_today": alerts_today,
            "avg_latency_ms": round(stats.get("avg_latency_ms", 0), 1),
            "avg_fps": round(stats.get("fps", 0), 1),
            "model_accuracy": 0,
            "uptime_pct": round(uptime_pct, 2),
            "processing_fps": round(stats.get("fps", 0), 1),
        }

    @staticmethod
    def to_camera_dict(camera) -> dict:
        return {
            "id": camera.id,
            "external_id": get_external_camera_id(camera.id),
            "name": camera.name,
            "server_id": camera.server_local_id,
            "status": camera.status,
            "fps": camera.fps,
            "resolution": camera.resolution,
            "location": camera.location or "",
        }
