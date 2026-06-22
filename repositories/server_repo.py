"""
Data access for ServerLocal entities.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from models import ServerLocal


class ServerRepository:
    __slots__ = ("db",)

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, server_id: str) -> ServerLocal | None:
        return await self.db.get(ServerLocal, server_id)

    async def ensure_exists(self, server_id: str, name: str | None = None) -> ServerLocal:
        server = await self.db.get(ServerLocal, server_id)
        if not server:
            server = ServerLocal(
                id=server_id,
                name=name or server_id,
                status="online",
            )
            self.db.add(server)
            await self.db.flush()
        return server
