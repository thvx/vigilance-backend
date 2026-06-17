"""
backend_external/routers/auth.py
"""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import create_access_token, pwd_context
from database import get_db
from fastapi import Depends
from models import User

router = APIRouter()


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
async def login(
    request: LoginRequest,
    db: AsyncSession = Depends(get_db)
):
    """Autenticar usuario frontend"""
    result = await db.execute(
        select(User).where(User.username == request.username)
    )
    user = result.scalar_one_or_none()

    if (
        user
        and user.is_active
        and user.hashed_password
        and pwd_context.verify(request.password, user.hashed_password)
    ):
        return {
            "access_token": create_access_token({
                "sub": user.username,
                "role": user.role
            }),
            "token_type": "bearer",
            "username": user.username
        }
    
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales inválidas"
    )


@router.post("/logout")
async def logout():
    """Cerrar sesión"""
    return {"status": "ok"}
