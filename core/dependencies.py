"""
FastAPI dependency injection factories.

Usage in routers:
    @router.get("/alerts")
    async def get_alerts(alert_repo: AlertRepository = Depends(get_alert_repo)):
        ...
"""

from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from repositories import AlertRepository, CameraRepository, FrameRepository, ServerRepository, UserRepository


async def get_alert_repo(db: AsyncSession = Depends(get_db)) -> AlertRepository:
    return AlertRepository(db)


async def get_camera_repo(db: AsyncSession = Depends(get_db)) -> CameraRepository:
    return CameraRepository(db)


async def get_frame_repo(db: AsyncSession = Depends(get_db)) -> FrameRepository:
    return FrameRepository(db)


async def get_server_repo(db: AsyncSession = Depends(get_db)) -> ServerRepository:
    return ServerRepository(db)


async def get_user_repo(db: AsyncSession = Depends(get_db)) -> UserRepository:
    return UserRepository(db)
