"""
/api/v1/cameras — camera endpoints.
"""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_any_authenticated
from database import get_db
from core.dependencies import get_camera_repo
from repositories import CameraRepository
from services.camera_service import CameraService
from services.ingestion_service import IngestionService
from services.live_frame_store import live_frame_store

router = APIRouter(dependencies=[Depends(require_any_authenticated)])


@router.get("")
async def get_cameras(
    server_id: str = None,
    db: AsyncSession = Depends(get_db),
    camera_repo: CameraRepository = Depends(get_camera_repo),
):
    if server_id:
        cameras = await IngestionService.get_cameras_by_server(server_id, db, use_cache=True)
    else:
        cams = await camera_repo.get_all()
        cameras = [CameraService.to_camera_dict(c) for c in cams]
    return {"cameras": cameras, "total": len(cameras)}


@router.get("/{camera_id}/snapshot.jpg")
async def get_camera_snapshot(camera_id: str):
    frame = live_frame_store.get_latest(camera_id)
    if not frame:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Snapshot no disponible todavia")
    return Response(
        content=frame.jpeg_bytes,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store, max-age=0",
            "X-Frame-Timestamp": frame.timestamp.isoformat(),
            "X-Frame-Width": str(frame.width),
            "X-Frame-Height": str(frame.height),
        },
    )


@router.get("/{camera_id}")
async def get_camera(
    camera_id: str,
    camera_repo: CameraRepository = Depends(get_camera_repo),
):
    camera = await camera_repo.get_by_id(camera_id)
    if not camera:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camara no encontrada")
    return CameraService.to_camera_dict(camera)
