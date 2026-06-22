"""
Data access for Camera entities.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Camera


class CameraRepository:
    __slots__ = ("db",)

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, camera_id: str) -> Camera | None:
        return await self.db.get(Camera, camera_id)

    async def get_all(self) -> list[Camera]:
        result = await self.db.execute(select(Camera).order_by(Camera.id))
        return list(result.scalars().all())

    async def get_by_server(self, server_id: str) -> list[Camera]:
        result = await self.db.execute(
            select(Camera).where(Camera.server_local_id == server_id)
        )
        return list(result.scalars().all())

    async def upsert(self, camera_id: str, *, defaults: dict) -> Camera:
        camera = await self.db.get(Camera, camera_id)
        if not camera:
            camera = Camera(id=camera_id, **defaults)
            self.db.add(camera)
        else:
            for k, v in defaults.items():
                setattr(camera, k, v)
        return camera

    async def count_by_status(self) -> dict[str, int]:
        result = await self.db.execute(
            select(Camera.status, func.count(Camera.id)).group_by(Camera.status)
        )
        counts: dict[str, int] = {}
        for status, count in result.all():
            counts[status] = count
        return counts

    async def flush(self) -> None:
        await self.db.flush()
