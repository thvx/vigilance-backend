"""
backend_external/services/alert_service.py
─────────────────────────────────────────────────────────
Lógica de generación y gestión de alertas
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from models import Alert, Frame
from core.metrics import metrics

log = logging.getLogger("alert_service")


class AlertService:
    """Servicio de gestión de alertas"""
    
    @staticmethod
    async def create_alert(
        camera_id: str,
        alert_type: str,
        confidence: float,
        severity: str = "medium",
        description: str = "",
        frame_id: Optional[str] = None,
        metadata: Optional[dict] = None,
        db: Optional[AsyncSession] = None
    ) -> Optional[str]:
        """
        Crear nueva alerta
        
        Retorna: alert_id
        """
        if not db:
            return None
        
        try:
            alert = Alert(
                id=str(uuid.uuid4()),
                camera_id=camera_id,
                frame_id=frame_id,
                alert_type=alert_type,
                confidence=confidence,
                severity=severity,
                description=description,
                metadata=metadata or {},
                created_at=datetime.now(timezone.utc),
                acknowledged=False
            )
            
            db.add(alert)
            await db.commit()
            
            metrics.record_alert_generated()
            log.info(f"✓ Alerta creada: {alert.id} ({alert_type})")
            
            return alert.id
            
        except Exception as e:
            log.error(f"Error creando alerta: {e}")
            await db.rollback()
            return None
    
    @staticmethod
    async def acknowledge_alert(
        alert_id: str,
        db: AsyncSession
    ) -> bool:
        """Marcar alerta como reconocida"""
        try:
            alert = await db.get(Alert, alert_id)
            if alert:
                alert.acknowledged = True
                await db.commit()
                log.info(f"✓ Alerta {alert_id} reconocida")
                return True
            return False
        except Exception as e:
            log.error(f"Error reconociendo alerta: {e}")
            return False
