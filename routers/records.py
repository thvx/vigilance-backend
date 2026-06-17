"""
Histórico de registros/alertas
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from database import get_db
from models import Frame, Alert
from services.ingestion_service import get_external_camera_id

router = APIRouter()


@router.get("/frames")
async def get_frames(
    camera_id: str = None,
    limit: int = 100,
    db: AsyncSession = Depends(get_db)
):
    """Obtener histórico de frames"""
    try:
        query = select(Frame).order_by(Frame.timestamp.desc()).limit(limit)
        
        if camera_id:
            query = query.where(Frame.camera_id == camera_id)
        
        result = await db.execute(query)
        frames = result.scalars().all()
        
        frames_data = [
            {
                "id": f.id,
                "camera_id": f.camera_id,
                "external_camera_id": get_external_camera_id(f.camera_id),
                "timestamp": f.timestamp.isoformat(),
                "width": f.width,
                "height": f.height,
                "processed": f.processed
            }
            for f in frames
        ]
        
        return {"frames": frames_data, "total": len(frames_data)}
        
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


@router.get("/alerts")
async def get_alerts_history(
    camera_id: str = None,
    limit: int = 100,
    db: AsyncSession = Depends(get_db)
):
    """Obtener histórico de alertas"""
    try:
        query = select(Alert).order_by(Alert.created_at.desc()).limit(limit)
        
        if camera_id:
            query = query.where(Alert.camera_id == camera_id)
        
        result = await db.execute(query)
        alerts = result.scalars().all()
        
        alerts_data = [
            {
                "id": a.id,
                "camera_id": a.camera_id,
                "external_camera_id": get_external_camera_id(a.camera_id),
                "alert_type": a.alert_type,
                "confidence": a.confidence,
                "severity": a.severity,
                "description": a.description,
                "created_at": a.created_at.isoformat(),
                "acknowledged": a.acknowledged
            }
            for a in alerts
        ]
        
        return {"alerts": alerts_data, "total": len(alerts_data)}
        
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )
