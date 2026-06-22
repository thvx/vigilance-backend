"""
/api/v1/records — historical frames and alerts.
"""

from fastapi import APIRouter, Depends, HTTPException, status

from auth import require_any_authenticated
from core.dependencies import get_alert_repo, get_frame_repo
from repositories import AlertRepository, FrameRepository
from services.ingestion_service import get_external_camera_id

router = APIRouter(dependencies=[Depends(require_any_authenticated)])


@router.get("/frames")
async def get_frames(
    camera_id: str = None,
    limit: int = 100,
    frame_repo: FrameRepository = Depends(get_frame_repo),
):
    frames = await frame_repo.get_recent(limit=limit, camera_id=camera_id)
    return {
        "frames": [
            {
                "id": f.id,
                "camera_id": f.camera_id,
                "external_camera_id": get_external_camera_id(f.camera_id),
                "timestamp": f.timestamp.isoformat(),
                "width": f.width,
                "height": f.height,
                "processed": f.processed,
            }
            for f in frames
        ],
        "total": len(frames),
    }


@router.get("/alerts")
async def get_alerts_history(
    camera_id: str = None,
    limit: int = 100,
    alert_repo: AlertRepository = Depends(get_alert_repo),
):
    alerts = await alert_repo.get_recent(limit, camera_id=camera_id)
    return {
        "alerts": [
            {
                "id": a.id,
                "camera_id": a.camera_id,
                "external_camera_id": get_external_camera_id(a.camera_id),
                "alert_type": a.alert_type,
                "confidence": a.confidence,
                "severity": a.severity,
                "description": a.description,
                "created_at": a.created_at.isoformat(),
                "acknowledged": a.acknowledged,
            }
            for a in alerts
        ],
        "total": len(alerts),
    }
