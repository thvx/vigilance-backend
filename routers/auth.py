"""
/api/v1/auth — Authentication, password management, and user administration.
"""

from __future__ import annotations

import secrets
import unicodedata
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from auth import (
    CurrentUser,
    create_access_token,
    pwd_context,
    require_admin,
    require_any_authenticated,
)
from database import get_db
from models import User

router = APIRouter()


# ── Schemas ──────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


class CreateUserRequest(BaseModel):
    first_name: str = Field(min_length=1, max_length=50)
    last_name: str = Field(min_length=1, max_length=50)
    email: EmailStr
    role: str = Field(pattern=r"^(admin|operator|viewer)$")


class ToggleUserRequest(BaseModel):
    is_active: bool


# ── Helpers ──────────────────────────────────────────────────────

def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text.lower().strip())
    return "".join(c for c in nfkd if not unicodedata.combining(c))


async def _generate_username(first_name: str, last_name: str, db: AsyncSession) -> str:
    base = _normalize(first_name) + _normalize(last_name)
    base = "".join(c for c in base if c.isalnum())
    candidate = base
    suffix = 0
    while True:
        exists = await db.execute(select(func.count()).where(User.username == candidate))
        if exists.scalar() == 0:
            return candidate
        suffix += 1
        candidate = f"{base}{suffix}"


def _generate_password() -> str:
    return secrets.token_urlsafe(12)


def _build_token_data(user: User) -> dict:
    return {
        "sub": user.username,
        "role": user.role,
        "force_password_change": user.force_password_change,
    }


def _user_response(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "role": user.role,
        "is_active": user.is_active,
        "force_password_change": user.force_password_change,
        "last_login": user.last_login.isoformat() if user.last_login else None,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


# ── Login ────────────────────────────────────────────────────────

@router.post("/login")
async def login(request: LoginRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.username == request.username))
    user = result.scalar_one_or_none()

    if (
        user
        and user.is_active
        and user.hashed_password
        and pwd_context.verify(request.password, user.hashed_password)
    ):
        user.last_login = datetime.now(timezone.utc)
        await db.commit()

        return {
            "access_token": create_access_token(_build_token_data(user)),
            "token_type": "bearer",
            "username": user.username,
            "role": user.role,
            "force_password_change": user.force_password_change,
        }

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales invalidas",
    )


@router.post("/logout")
async def logout():
    return {"status": "ok"}


# ── Profile ──────────────────────────────────────────────────────

@router.get("/me")
async def get_me(
    current_user: CurrentUser = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.username == current_user.username))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    return _user_response(user)


# ── Password Change ──────────────────────────────────────────────

@router.post("/change-password")
async def change_password(
    request: ChangePasswordRequest,
    current_user: CurrentUser = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.username == current_user.username))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    if not pwd_context.verify(request.current_password, user.hashed_password):
        raise HTTPException(status_code=400, detail="Contrasena actual incorrecta")

    if request.current_password == request.new_password:
        raise HTTPException(status_code=400, detail="La nueva contrasena debe ser diferente a la actual")

    user.hashed_password = pwd_context.hash(request.new_password)
    user.force_password_change = False
    user.password_changed_at = datetime.now(timezone.utc)
    await db.commit()

    new_token = create_access_token(_build_token_data(user))
    return {
        "status": "ok",
        "access_token": new_token,
        "token_type": "bearer",
        "force_password_change": False,
    }


# ── User Administration (admin only) ─────────────────────────────

@router.get("/users")
async def list_users(
    _current_user: CurrentUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).order_by(User.created_at.desc()))
    users = result.scalars().all()
    return {"users": [_user_response(u) for u in users], "total": len(users)}


@router.post("/users", status_code=201)
async def create_user(
    request: CreateUserRequest,
    _current_user: CurrentUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    existing_email = await db.execute(select(User).where(User.email == request.email))
    if existing_email.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="El email ya esta registrado")

    username = await _generate_username(request.first_name, request.last_name, db)
    temp_password = _generate_password()

    user = User(
        id=username,
        username=username,
        first_name=request.first_name.strip(),
        last_name=request.last_name.strip(),
        email=request.email,
        hashed_password=pwd_context.hash(temp_password),
        role=request.role,
        is_active=True,
        force_password_change=True,
    )
    db.add(user)
    await db.commit()

    return {
        **_user_response(user),
        "temporary_password": temp_password,
    }


@router.patch("/users/{user_id}/toggle")
async def toggle_user(
    user_id: str,
    payload: ToggleUserRequest,
    _current_user: CurrentUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    user.is_active = payload.is_active
    await db.commit()
    return _user_response(user)
