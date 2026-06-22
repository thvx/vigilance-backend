"""
Data access for User entities.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from models import User


class UserRepository:
    __slots__ = ("db",)

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_username(self, username: str) -> User | None:
        result = await self.db.execute(
            select(User).where(User.username == username)
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: str) -> User | None:
        return await self.db.get(User, user_id)

    async def get_by_email(self, email: str) -> User | None:
        result = await self.db.execute(
            select(User).where(User.email == email)
        )
        return result.scalar_one_or_none()

    async def get_all(self) -> list[User]:
        result = await self.db.execute(
            select(User).order_by(User.created_at.desc())
        )
        return list(result.scalars().all())

    async def username_exists(self, username: str) -> bool:
        count = await self.db.scalar(
            select(func.count()).where(User.username == username)
        )
        return (count or 0) > 0

    async def create(self, user: User) -> User:
        self.db.add(user)
        await self.db.commit()
        return user

    async def update_password(
        self,
        user_id: str,
        hashed_password: str,
        force_change: bool = False,
    ) -> bool:
        user = await self.db.get(User, user_id)
        if not user:
            return False
        user.hashed_password = hashed_password
        user.force_password_change = force_change
        user.password_changed_at = datetime.now(timezone.utc)
        await self.db.commit()
        return True

    async def update_last_login(self, user_id: str) -> None:
        user = await self.db.get(User, user_id)
        if user:
            user.last_login = datetime.now(timezone.utc)
            await self.db.commit()

    async def toggle_active(self, user_id: str, is_active: bool) -> User | None:
        user = await self.db.get(User, user_id)
        if not user:
            return None
        user.is_active = is_active
        await self.db.commit()
        return user
