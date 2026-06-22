"""
/api/v1/alerts — alert endpoints.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_any_authenticated, require_operator
from database import get_db
from core.dependencies import get_alert_repo
from repositories import AlertRepository
from services.alert_service import AlertService
from services.ingestion_service import IngestionService

router = APIRouter(dependencies=[Depends(require_any_authenticated)])


@router.get("")
async def get_alerts(
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
):
    alerts = await IngestionService.get_recent_alerts(db, limit, use_cache=True)
    return {"alerts": alerts, "total": len(alerts)}


@router.post("/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: str,
    _current_user=Depends(require_operator),
    alert_repo: AlertRepository = Depends(get_alert_repo),
):
    success = await AlertService.acknowledge_alert(alert_repo, alert_id)
    if success:
        await IngestionService.invalidate_alerts_cache()
        return {"status": "ok"}
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alerta no encontrada")
