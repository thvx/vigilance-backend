"""
backend_external/config.py
─────────────────────────────────────────────────────────
Configuración centralizada para backend externo (Cloud)
"""

import os
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:password@db:5432/vigilance"
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "password"
    POSTGRES_DB: str = "vigilance"
    
    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    
    # Server
    PORT: int = 8000
    HOST: str = "0.0.0.0"
    LOG_LEVEL: str = "INFO"
    
    # Security
    SECRET_KEY: str = "change-me-in-production-very-long-string"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    
    # CORS
    CORS_ORIGINS: list = ["*"]  # Especificar en producción
    
    # AI Engine
    AI_ENGINE_ENABLED: bool = True
    AI_MODEL: str = "videomae_large"
    FRAME_BATCH_SIZE: int = 4
    
    # Storage
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_USER: str = "minioadmin"
    MINIO_PASSWORD: str = "minioadmin"
    
    # Servidor Local (para autenticación)
    LOCAL_SERVER_TOKENS: dict = {
        "local_1": "token_local_server_1",
        "local_2": "token_local_server_2"
    }
    
    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()
