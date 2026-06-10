"""
backend_external/routers/cameras.py

⚡ Optimizado para baja latencia
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from database import get_db
from models import Camera
from services.ingestion_service import IngestionService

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
                    "name": c.name,
                    "status": c.status,
                    "fps": c.fps,
                    "resolution": c.resolution
                }
                for c in cams
            ]
        
        return {"cameras": cameras, "total": len(cameras)}
        
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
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
            "name": camera.name,
            "status": camera.status,
            "fps": camera.fps,
            "resolution": camera.resolution
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )
