"""
backend_external/routers/auth.py
"""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

router = APIRouter()


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
async def login(request: LoginRequest):
    """Autenticar usuario frontend"""
    # TODO: Implementar con verificación de DB
    if request.username == "admin" and request.password == "admin":
        return {
            "access_token": "token_123",
            "token_type": "bearer"
        }
    
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales inválidas"
    )


@router.post("/logout")
async def logout():
    """Cerrar sesión"""
    return {"status": "ok"}
