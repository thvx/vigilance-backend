"""
services/api/routers/auth.py
─────────────────────────────
JWT authentication with role-based access control.
Roles: admin > supervisor > operator
"""
from __future__ import annotations

import os
import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, Field
from sqlalchemy import text

log = logging.getLogger("auth")

SECRET_KEY  = os.environ.get("SECRET_KEY", "change_me")
ALGORITHM   = "HS256"
TOKEN_TTL   = timedelta(hours=8)

# Validate SECRET_KEY in production
if SECRET_KEY == "change_me":
    log.warning("SECRET_KEY not set! Using default 'change_me'. Set SECRET_KEY environment variable in production.")

router = APIRouter()
pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2  = OAuth2PasswordBearer(tokenUrl="/api/auth/token", scopes={})

ROLE_HIERARCHY = {"admin": 3, "supervisor": 2, "operator": 1}


# ── Schemas ────────────────────────────────────────────────────────
class Token(BaseModel):
    """JWT authentication token response."""
    access_token: str
    token_type:   str = "bearer"
    role:         str
    username:     str

    class Config:
        json_schema_extra = {
            "example": {
                "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiI1MzBkMzg3Yi1kOWU4LTQxMzctOWZjZC0yMmFhOGU5ZWI4ZmQiLCJ1c2VybmFtZSI6ImFkbWluIiwicm9sZSI6ImFkbWluIiwiZXhwIjoxNzEyMjEyODAwfQ.xR8Z...",
                "token_type": "bearer",
                "role": "admin",
                "username": "admin"
            }
        }


class CurrentUser(BaseModel):
    """Current authenticated user information."""
    user_id:  str
    username: str
    role:     str


# ── Token endpoint ─────────────────────────────────────────────────
@router.post("/token", response_model=Token, summary="Autenticar y obtener token JWT")
async def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    request: Request,
):
    """
    Autentica un usuario y retorna un token JWT válido por 8 horas.
    Incluir token en header Authorization para acceso a otros endpoints.
    """
    async with request.app.state.db_session() as session:
        row = (await session.execute(
            text("SELECT id, password_hash, role FROM users WHERE username = :u AND active = TRUE"),
            {"u": form.username},
        )).fetchone()

    if not row or not pwd_ctx.verify(form.password, row.password_hash):
        log.warning("Failed login attempt for user: %s", form.username)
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
    log.info("User logged in: %s (role: %s)", form.username, row.role)
    return Token(access_token=token, role=row.role, username=form.username)


# ── Get current user ──────────────────────────────────────────────
@router.get("/me", response_model=CurrentUser, summary="Obtener información del usuario autenticado")
async def get_me(
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> CurrentUser:
    """
    Retorna la información del usuario actual basado en el token JWT.
    """
    return user


# ── Dependency: current user ───────────────────────────────────────
async def get_current_user(token: Annotated[str, Depends(oauth2)]) -> CurrentUser:
    """
    Validates JWT token and returns current user information.
    Raises HTTPException with 401 if token is invalid or expired.
    """
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        sub: str = payload.get("sub")
        if sub is None:
            log.warning("Token missing 'sub' claim")
            raise credentials_exc
        
        return CurrentUser(
            user_id=sub,
            username=payload.get("username", "unknown"),
            role=payload.get("role", "operator"),
        )
    except JWTError as e:
        log.warning("JWT validation failed: %s", str(e))
        raise credentials_exc


def require_role(min_role: str):
    """
    Factory: returns a dependency that enforces a minimum role.
    
    Usage in endpoints:
    ```python
    @router.get("/admin-only")
    async def admin_endpoint(user: Annotated[CurrentUser, Depends(require_role("admin"))]):
        return {"user": user}
    ```
    """
    async def _check(user: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
        user_level = ROLE_HIERARCHY.get(user.role, 0)
        min_level = ROLE_HIERARCHY.get(min_role, 0)
        if user_level < min_level:
            log.warning("User %s (role: %s) attempted to access %s endpoint", user.username, user.role, min_role)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires minimum role: {min_role}"
            )
        return user
    return _check
