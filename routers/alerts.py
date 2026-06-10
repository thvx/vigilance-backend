"""
backend_external/routers/alerts.py

⚡ Optimizado para baja latencia con caché
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from services.alert_service import AlertService
from services.ingestion_service import IngestionService

router = APIRouter()


@router.get("")
async def get_alerts(
    limit: int = 50,
    db: AsyncSession = Depends(get_db)
):
    """
    Obtener alertas recientes
    
    ⚡ Usa caché - primera llamada es rápida
    """
    try:
        alerts = await IngestionService.get_recent_alerts(db, limit, use_cache=True)
        return {"alerts": alerts, "total": len(alerts)}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


@router.post("/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Marcar alerta como reconocida"""
    success = await AlertService.acknowledge_alert(alert_id, db)
    
    if success:
        # Invalidar cache después de cambio
        await IngestionService.invalidate_alerts_cache()
        return {"status": "ok"}
    
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Alerta no encontrada"
    )
