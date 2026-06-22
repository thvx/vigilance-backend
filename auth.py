"""
auth.py — Authentication for local servers and frontend users.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hmac import compare_digest
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel

from config import settings

security = HTTPBearer()
pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

CHANGE_PASSWORD_PATHS = {"/api/v1/auth/change-password", "/api/auth/change-password"}


class CurrentUser(BaseModel):
    username: str
    role: str
    force_password_change: bool


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


async def verify_local_server_token(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> str:
    token = credentials.credentials
    for server_id, valid_token in settings.LOCAL_SERVER_TOKENS.items():
        if compare_digest(token, valid_token):
            return server_id
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token invalido")


async def verify_jwt_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> CurrentUser:
    token = credentials.credentials
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        sub: str | None = payload.get("sub")
        if sub is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token invalido")

        user = CurrentUser(
            username=sub,
            role=payload.get("role", "viewer"),
            force_password_change=payload.get("force_password_change", False),
        )

        if user.force_password_change and request.url.path not in CHANGE_PASSWORD_PATHS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="password_change_required",
                headers={"X-Force-Password-Change": "true"},
            )

        return user
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token invalido")


def require_role(*allowed_roles: str):
    async def check_role(
        request: Request,
        credentials: HTTPAuthorizationCredentials = Depends(security),
    ) -> CurrentUser:
        user = await verify_jwt_token(request, credentials)
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Permisos insuficientes",
            )
        return user
    return check_role


require_admin = require_role("admin")
require_operator = require_role("admin", "operator")
require_any_authenticated = verify_jwt_token
