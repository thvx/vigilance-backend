"""
Centralized configuration — all settings from environment / .env file.
"""

from __future__ import annotations

from pydantic import model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Environment
    ENVIRONMENT: str = "development"

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@db:5432/vigilance"
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "vigilance"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_TIMEOUT: int = 30

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # Server
    PORT: int = 8000
    HOST: str = "0.0.0.0"
    LOG_LEVEL: str = "INFO"

    # Security — no insecure defaults
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # CORS — empty by default, must be configured per environment
    CORS_ORIGINS: list = []

    # AI Engine
    AI_ENGINE_ENABLED: bool = True
    AI_VIDEOMAE_MODEL: str = "MCG-NJU/videomae-base-finetuned-kinetics"
    AI_ONNX_MODEL_PATH: str = "data/models/crime_classifier.onnx"
    AI_DEVICE: str = "cpu"
    AI_HALF_PRECISION: bool = False
    AI_INFERENCE_WORKERS: int = 2
    AI_CONFIDENCE_THRESHOLD: float = 0.40
    AI_CLIPS_DIR: str = "data/clips"

    # Storage
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_USER: str = "minioadmin"
    MINIO_PASSWORD: str = "minioadmin"

    # Local server auth — no insecure defaults
    LOCAL_SERVER_TOKENS: dict

    @model_validator(mode="after")
    def _validate_security(self) -> "Settings":
        if self.ENVIRONMENT != "development":
            if "change-me" in self.SECRET_KEY.lower():
                raise ValueError("SECRET_KEY must be changed for non-development environments")
            if len(self.SECRET_KEY) < 32:
                raise ValueError("SECRET_KEY must be at least 32 characters in production")
        return self

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = Settings()
