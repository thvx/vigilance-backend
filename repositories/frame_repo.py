"""
Data access for Frame entities.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Frame


class FrameRepository:
    __slots__ = ("db",)

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_recent(
        self,
        limit: int = 100,
        camera_id: str | None = None,
    ) -> list[Frame]:
        query = select(Frame).order_by(Frame.timestamp.desc()).limit(limit)
        if camera_id:
            query = query.where(Frame.camera_id == camera_id)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    def add(self, frame: Frame) -> None:
        self.db.add(frame)
