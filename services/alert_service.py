"""
Business logic for alerts.
"""

from __future__ import annotations

import logging
import uuid

from models import Alert
from core.metrics import metrics
from repositories import AlertRepository

log = logging.getLogger("alert_service")


class AlertService:

    @staticmethod
    async def create_alert(
        repo: AlertRepository,
        *,
        camera_id: str,
        alert_type: str,
        confidence: float,
        severity: str = "medium",
        description: str = "",
        frame_id: str | None = None,
        metadata: dict | None = None,
    ) -> str | None:
        try:
            alert = Alert(
                id=str(uuid.uuid4()),
                camera_id=camera_id,
                frame_id=frame_id,
                alert_type=alert_type,
                confidence=confidence,
                severity=severity,
                description=description,
                alert_metadata=metadata or {},
                acknowledged=False,
            )
            await repo.create(alert)
            metrics.record_alert_generated()
            log.info("Alerta creada: %s (%s)", alert.id, alert_type)
            return alert.id
        except Exception as e:
            log.error("Error creando alerta: %s", e)
            return None

    @staticmethod
    async def acknowledge_alert(repo: AlertRepository, alert_id: str) -> bool:
        success = await repo.acknowledge(alert_id)
        if success:
            log.info("Alerta %s reconocida", alert_id)
        return success


async def handle_anomaly_event(data: dict) -> None:
    """Handler for vigilance:anomaly_detected events from Redis Pub/Sub."""
    from database import async_session
    from repositories import AlertRepository
    from services.ingestion_service import IngestionService
    from websocket_hub import ws_hub

    camera_id = data.get("camera_id")
    alert_type = data.get("alert_type", "unknown")
    confidence = data.get("confidence", 0.0)
    severity = data.get("severity", "medium")
    description = data.get("description", "")
    metadata = data.get("metadata")
    clip_url = data.get("clip_url")
    thumbnail_url = data.get("thumbnail_url")

    try:
        async with async_session() as db:
            repo = AlertRepository(db)
            alert = Alert(
                id=str(uuid.uuid4()),
                camera_id=camera_id,
                alert_type=alert_type,
                confidence=confidence,
                severity=severity,
                description=description,
                alert_metadata=metadata or {},
                clip_url=clip_url,
                thumbnail_url=thumbnail_url,
                acknowledged=False,
            )
            await repo.create(alert)
            metrics.record_alert_generated()

            await IngestionService.invalidate_alerts_cache()

            await ws_hub.broadcast_alert({
                "id": alert.id,
                "camera_id": camera_id,
                "alert_type": alert_type,
                "confidence": confidence,
                "severity": severity,
                "description": description,
                "clip_url": clip_url,
                "thumbnail_url": thumbnail_url,
                "timestamp": alert.created_at.isoformat() if alert.created_at else None,
            }, camera_id=camera_id)

            from core.events import publish
            await publish("vigilance:alert_created", {
                "id": alert.id,
                "camera_id": camera_id,
                "alert_type": alert_type,
            })

            log.info("Alerta creada via event bus: %s (%s)", alert.id, alert_type)
    except Exception as e:
        log.error("Error en handle_anomaly_event: %s", e)
