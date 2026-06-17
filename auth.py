"""
backend_external/auth.py
─────────────────────────────────────────────────────────
Autenticación para servidores locales y usuarios frontend
"""

from datetime import datetime, timedelta, timezone
from hmac import compare_digest
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from passlib.context import CryptContext

from config import settings

security = HTTPBearer()
pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    """Crear JWT token"""
    to_encode = data.copy()
    
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire})
    
    encoded_jwt = jwt.encode(
        to_encode,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM
    )
    
    return encoded_jwt


async def verify_local_server_token(credentials: HTTPAuthorizationCredentials = Depends(security)) -> str:
    """
    Verificar token del servidor local
    
    Los servidores locales se autentican con tokens pre-configurados
    """
    token = credentials.credentials
    
    # Verificar si es un token local válido
    for server_id, valid_token in settings.LOCAL_SERVER_TOKENS.items():
        if compare_digest(token, valid_token):
            return server_id
    
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token inválido"
    )


async def verify_jwt_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    """Verificar JWT token del usuario"""
    token = credentials.credentials
    
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM]
        )
        sub: str = payload.get("sub")
        if sub is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token inválido"
            )
        return sub
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido"
        )
