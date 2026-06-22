"""
Datos iniciales seguros para el backend central.
"""
from __future__ import annotations

import os

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import pwd_context
from models import Camera, ServerLocal, User
from services.ingestion_service import build_central_camera_id

DEFAULT_SERVER_ID = "local_1"
DEFAULT_SEED_PASSWORD = os.getenv("SEED_USER_PASSWORD", "ChangeMe123!")

CAMERAS = [
    {
        "id": "CAM 29",
        "name": "Tupac Amaru / Chinchaysuyo (Mercado Inca)",
        "fps": 15,
        "resolution": "1920x1080",
        "location": "11°58'48.3''S 77°03'32.0''W",
    },
    {
        "id": "CAM 36",
        "name": "Tupac Amaru / Los Pinos",
        "fps": 15,
        "resolution": "1280x720",
        "location": "11°59'52.0''S 77°03'18.1''W",
    },
    {
        "id": "CAM 44",
        "name": "Tupac Amaru / Pacifico (Puente)",
        "fps": 15,
        "resolution": "1920x1080",
        "location": "11°59'39.8''S 77°03'24.1''W",
    },
    {
        "id": "CAM 47",
        "name": "Condorcanqui",
        "fps": 15,
        "resolution": "1920x1080",
        "location": "11°58'20.0''S 77°02'44.0''W",
    },
    {
        "id": "CAM 50",
        "name": "Tupac Amaru / Izaguirre",
        "fps": 15,
        "resolution": "1920x1080",
        "location": "11°59'19.9''S 77°03'26.1''W",
    },
    {
        "id": "CAM 74",
        "name": "Av. Industrial / Pacifico",
        "fps": 15,
        "resolution": "1920x1080",
        "location": "11°59'42.4''S 77°03'31.8''W",
    },
]

USERS = [
    ("admin1", "admin1@vigilance.local", "admin"),
    ("admin2", "admin2@vigilance.local", "admin"),
    ("operator1", "operator1@vigilance.local", "operator"),
    ("operator2", "operator2@vigilance.local", "operator"),
    ("viewer1", "viewer1@vigilance.local", "viewer"),
    ("viewer2", "viewer2@vigilance.local", "viewer"),
]


async def seed_initial_data(db: AsyncSession) -> None:
    """Cargar datos base de forma idempotente."""
    server = await db.get(ServerLocal, DEFAULT_SERVER_ID)
    if not server:
        server = ServerLocal(
            id=DEFAULT_SERVER_ID,
            name="Servidor Local 1",
            status="offline",
        )
        db.add(server)

    for camera_data in CAMERAS:
        camera_id = build_central_camera_id(DEFAULT_SERVER_ID, camera_data["id"])
        camera = await db.get(Camera, camera_id)
        if not camera:
            camera = Camera(
                id=camera_id,
                server_local_id=DEFAULT_SERVER_ID,
                status="offline",
            )
            db.add(camera)

        camera.name = camera_data["name"]
        camera.location = camera_data["location"]
        camera.fps = camera_data["fps"]
        camera.resolution = camera_data["resolution"]

    password_hash = pwd_context.hash(DEFAULT_SEED_PASSWORD)
    for username, email, role in USERS:
        result = await db.execute(select(User).where(User.username == username))
        user = result.scalar_one_or_none()
        if not user:
            user = User(
                id=username,
                username=username,
                email=email,
                hashed_password=password_hash,
                force_password_change=True,
            )
            db.add(user)
        user.role = role
        user.is_active = True

    await db.commit()
