"""
backend_external/database.py
─────────────────────────────────────────────────────────
Configuración de base de datos (SQLAlchemy + PostgreSQL)
"""

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from config import settings

# Motor de base de datos
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_size=10,
    max_overflow=20,
)

# Session factory
async_session = sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False
)


async def get_db():
    """Dependency para inyectar sesión de DB en endpoints"""
    async with async_session() as session:
        try:
            yield session
        finally:
            await session.close()
