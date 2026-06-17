"""
backend_external/routers/cameras.py

⚡ Optimizado para baja latencia
"""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from database import get_db
from models import Camera
from services.ingestion_service import IngestionService, get_external_camera_id
from services.live_frame_store import live_frame_store

router = APIRouter()


@router.get("")
async def get_cameras(
    server_id: str = None,
    db: AsyncSession = Depends(get_db)
):
    """
    Obtener cámaras
    
    ⚡ Si se especifica server_id, usa caché
    """
    try:
        if server_id:
            cameras = await IngestionService.get_cameras_by_server(
                server_id,
                db,
                use_cache=True
            )
        else:
            # Obtener todas sin cache
            query = select(Camera)
            result = await db.execute(query)
            cams = result.scalars().all()
            
            cameras = [
                {
                    "id": c.id,
                    "external_id": get_external_camera_id(c.id),
                    "name": c.name,
                    "server_id": c.server_local_id,
                    "status": c.status,
                    "fps": c.fps,
                    "resolution": c.resolution,
                    "location": c.location or ""
                }
                for c in cams
            ]
        
        return {"cameras": cameras, "total": len(cameras)}
        
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


@router.get("/{camera_id}/snapshot.jpg")
async def get_camera_snapshot(camera_id: str):
    """Obtener el ultimo JPEG recibido para una camara."""
    frame = live_frame_store.get_latest(camera_id)
    if not frame:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Snapshot no disponible todavia"
        )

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
    db: AsyncSession = Depends(get_db)
):
    """Obtener detalles de cámara específica"""
    try:
        camera = await db.get(Camera, camera_id)
        
        if not camera:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Cámara no encontrada"
            )
        
        return {
            "id": camera.id,
            "external_id": get_external_camera_id(camera.id),
            "name": camera.name,
            "server_id": camera.server_local_id,
            "status": camera.status,
            "fps": camera.fps,
            "resolution": camera.resolution,
            "location": camera.location or ""
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )
