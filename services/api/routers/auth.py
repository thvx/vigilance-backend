"""
services/api/routers/auth.py
─────────────────────────────
JWT authentication with role-based access control.
Roles: admin > supervisor > operator
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel
from sqlalchemy import text

SECRET_KEY  = os.environ.get("SECRET_KEY", "change_me")
ALGORITHM   = "HS256"
TOKEN_TTL   = timedelta(hours=8)

router = APIRouter()
pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2  = OAuth2PasswordBearer(tokenUrl="/api/auth/token")

ROLE_HIERARCHY = {"admin": 3, "supervisor": 2, "operator": 1}


# ── Schemas ────────────────────────────────────────────────────────
class Token(BaseModel):
    access_token: str
    token_type:   str = "bearer"
    role:         str
    username:     str


class CurrentUser(BaseModel):
    user_id:  str
    username: str
    role:     str


# ── Token endpoint ─────────────────────────────────────────────────
@router.post("/token", response_model=Token)
async def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    request: Request,
):
    async with request.app.state.db_session() as session:
        row = (await session.execute(
            text("SELECT id, password_hash, role FROM users WHERE username = :u AND active = TRUE"),
            {"u": form.username},
        )).fetchone()

    if not row or not pwd_ctx.verify(form.password, row.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = {
        "sub":      str(row.id),
        "username": form.username,
        "role":     row.role,
        "exp":      datetime.now(timezone.utc) + TOKEN_TTL,
    }
    token = jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)
    return Token(access_token=token, role=row.role, username=form.username)


# ── Dependency: current user ───────────────────────────────────────
async def get_current_user(token: Annotated[str, Depends(oauth2)]) -> CurrentUser:
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return CurrentUser(
            user_id=payload["sub"],
            username=payload["username"],
            role=payload["role"],
        )
    except JWTError:
        raise credentials_exc


def require_role(min_role: str):
    """Factory: returns a dependency that enforces a minimum role."""
    async def _check(user: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
        if ROLE_HIERARCHY.get(user.role, 0) < ROLE_HIERARCHY.get(min_role, 0):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user
    return _check
