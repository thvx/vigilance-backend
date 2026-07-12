"""
Data access for Speaker entities.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Speaker


class SpeakerRepository:
    __slots__ = ("db",)

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_all(self) -> list[Speaker]:
        result = await self.db.execute(select(Speaker).order_by(Speaker.id))
        return list(result.scalars().all())

    async def get_by_id(self, speaker_id: str) -> Speaker | None:
        return await self.db.get(Speaker, speaker_id)

    async def get_by_camera(self, camera_id: str) -> Speaker | None:
        result = await self.db.execute(
            select(Speaker).where(Speaker.camera_id == camera_id)
        )
        return result.scalar_one_or_none()

    async def get_enabled(self) -> list[Speaker]:
        result = await self.db.execute(
            select(Speaker).where(Speaker.enabled.is_(True))
        )
        return list(result.scalars().all())

    async def set_enabled(self, speaker_id: str, enabled: bool) -> Speaker | None:
        speaker = await self.db.get(Speaker, speaker_id)
        if not speaker:
            return None
        speaker.enabled = enabled
        await self.db.commit()
        await self.db.refresh(speaker)
        return speaker

    async def set_volume(self, speaker_id: str, volume: int) -> Speaker | None:
        speaker = await self.db.get(Speaker, speaker_id)
        if not speaker:
            return None
        speaker.volume = max(0, min(100, volume))
        await self.db.commit()
        await self.db.refresh(speaker)
        return speaker

    async def update_ping(
        self, speaker_id: str, status: str, latency_ms: float | None
    ) -> None:
        speaker = await self.db.get(Speaker, speaker_id)
        if not speaker:
            return
        speaker.status = status
        speaker.last_ping_ms = latency_ms
        speaker.last_ping_at = datetime.now(timezone.utc)
        await self.db.commit()

    async def upsert(self, speaker_id: str, defaults: dict) -> Speaker:
        speaker = await self.db.get(Speaker, speaker_id)
        if not speaker:
            speaker = Speaker(id=speaker_id, **defaults)
            self.db.add(speaker)
        else:
            for k, v in defaults.items():
                if k not in ("enabled",):
                    setattr(speaker, k, v)
        await self.db.flush()
        return speaker
