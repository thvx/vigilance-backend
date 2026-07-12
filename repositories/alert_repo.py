"""
Data access for Alert entities.

All database queries for alerts live here — routers and services
never build SQLAlchemy queries directly.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from models import Alert


class AlertRepository:
    __slots__ = ("db",)

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, alert_id: str, *, load_camera: bool = False) -> Alert | None:
        if load_camera:
            result = await self.db.execute(
                select(Alert)
                .options(selectinload(Alert.camera))
                .where(Alert.id == alert_id)
            )
            return result.scalar_one_or_none()
        return await self.db.get(Alert, alert_id)

    async def get_recent(
        self,
        limit: int = 50,
        *,
        camera_id: str | None = None,
        load_camera: bool = False,
    ) -> list[Alert]:
        query = select(Alert).order_by(Alert.created_at.desc()).limit(limit)
        if camera_id:
            query = query.where(Alert.camera_id == camera_id)
        if load_camera:
            query = query.options(selectinload(Alert.camera))
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def get_active(self, limit: int = 50) -> list[Alert]:
        result = await self.db.execute(
            select(Alert)
            .options(selectinload(Alert.camera))
            .where(Alert.validation_status == "pending")
            .order_by(Alert.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_paginated(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        search: str | None = None,
        alert_type: str | None = None,
        validation_status: str | None = None,
    ) -> tuple[list[Alert], int]:
        base_filters = []
        if search:
            base_filters.append(Alert.description.ilike(f"%{search}%"))
        if alert_type:
            base_filters.append(Alert.alert_type == alert_type)
        if validation_status is not None:
            base_filters.append(Alert.validation_status == validation_status)

        count_query = select(func.count(Alert.id))
        for f in base_filters:
            count_query = count_query.where(f)
        total = await self.db.scalar(count_query) or 0

        query = (
            select(Alert)
            .options(selectinload(Alert.camera))
            .order_by(Alert.created_at.desc())
        )
        for f in base_filters:
            query = query.where(f)
        query = query.limit(page_size).offset((page - 1) * page_size)

        result = await self.db.execute(query)
        return list(result.scalars().all()), total

    async def create(self, alert: Alert) -> Alert:
        self.db.add(alert)
        await self.db.commit()
        return alert

    async def acknowledge(self, alert_id: str) -> bool:
        return await self.set_validation_status(alert_id, "confirmed") is not None

    async def set_validation_status(self, alert_id: str, status: str) -> Alert | None:
        result = await self.db.execute(
            select(Alert)
            .options(selectinload(Alert.camera))
            .where(Alert.id == alert_id)
        )
        alert = result.scalar_one_or_none()
        if not alert:
            return None
        alert.validation_status = status
        alert.acknowledged = status != "pending"
        alert.validated_at = func.now() if status != "pending" else None
        await self.db.commit()
        await self.db.refresh(alert)
        return alert

    async def delete(self, alert_id: str) -> tuple[str | None, str | None] | None:
        """Delete the alert row. Returns (clip_url, thumbnail_url) so the
        caller can remove the underlying files, or None if not found."""
        alert = await self.db.get(Alert, alert_id)
        if not alert:
            return None
        clip_url, thumbnail_url = alert.clip_url, alert.thumbnail_url
        await self.db.delete(alert)
        await self.db.commit()
        return clip_url, thumbnail_url

    async def count_today(self) -> int:
        start_of_day = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return await self.db.scalar(
            select(func.count(Alert.id)).where(Alert.created_at >= start_of_day)
        ) or 0
