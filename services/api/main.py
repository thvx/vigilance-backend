"""
services/api/main.py
─────────────────────
FastAPI application factory.
Registers routers, lifespan events, CORS, and exception handlers.
"""
from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from routers import alerts, cameras, export, metrics, auth, streams, records
from ws.live_feed import router as ws_router
from shared.redis_client import RedisStreams
from middleware.security import SecurityHeadersMiddleware, RequestLoggingMiddleware

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("api")

DATABASE_URL  = os.environ["DATABASE_URL"]
REDIS_URL     = os.environ["REDIS_URL"]
CAMERAS_CFG   = os.environ.get("CAMERAS_CONFIG", "/config/cameras.json")


# ── Application state (shared via app.state) ──────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    cameras = json.loads(Path(CAMERAS_CFG).read_text())
    app.state.cameras = {c["id"]: c for c in cameras}

    engine = create_async_engine(DATABASE_URL, pool_size=10, echo=False)
    app.state.db_engine = engine
    app.state.db_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    redis = RedisStreams(REDIS_URL)
    await redis.connect()
    app.state.redis = redis

    log.info("API started — %d cameras configured", len(cameras))
    yield

    # Shutdown
    await redis.close()
    await engine.dispose()


app = FastAPI(
    title="Sistema de Vigilancia Municipal",
    version="1.0.0",
    description="""
## 📹 API de Vigilancia Municipal

Sistema integral de gestión de alertas de seguridad con:

### Características principales
- **Gestión de cámaras**: Monitoreo en tiempo real de múltiples cámaras IP/RTSP
- **Detección de amenazas**: IA para detectar asaltos, robos, intrusiones, vandalismo
- **Sistema de alertas**: Alertas en tiempo real con validación manual
- **Registros históricos**: Almacenamiento y búsqueda de eventos
- **Exportación**: Reportes en Excel y archivos ZIP con evidencia
- **WebSocket en vivo**: Eventos en tiempo real via WebSocket
- **Autenticación**: JWT con control de acceso basado en roles (RBAC)

### Roles y permisos
- **admin**: Acceso total al sistema
- **supervisor**: Puede validar alertas + acceso a todos los datos
- **operator**: Puede exportar datos + acceso de lectura

### Documentación interactiva
- Swagger UI: http://localhost:8000/api/docs
- ReDoc: http://localhost:8000/api/redoc

### Autenticación
Todos los endpoints requieren token JWT excepto `/api/auth/token`.
Incluir en header: `Authorization: Bearer <token>`

### Rate limiting
No aplicado (configurar en nginx para producción)

### Versión de API
v1.0.0 - Abril 2026
    """,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    lifespan=lifespan,
)

# ── CORS Configuration ────────────────────────────────────────────
# Allow frontend (both dev and prod) to communicate with backend
ALLOWED_ORIGINS = os.environ.get("ALLOWED_ORIGINS", "").split(",") if os.environ.get("ALLOWED_ORIGINS") else [
    "http://localhost",
    "http://localhost:5173",    # Vite dev server
    "http://localhost:3000",    # Production fallback
    "http://127.0.0.1",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:3000",
]

# Configure CORS with security best practices
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=[
        "Content-Type",
        "Authorization",
        "Accept",
        "Origin",
        "X-Requested-With",
    ],
    expose_headers=[
        "Content-Disposition",
        "Content-Type",
        "Content-Length",
    ],
    max_age=3600,  # Cache preflight 1 hour
)

# Add security headers middleware (must be after CORS)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestLoggingMiddleware)

# ── Routers ───────────────────────────────────────────────────────
app.include_router(auth.router,    prefix="/api/auth",    tags=["auth"])
app.include_router(cameras.router, prefix="/api/cameras", tags=["cameras"])
app.include_router(alerts.router,  prefix="/api/alerts",  tags=["alerts"])
app.include_router(metrics.router, prefix="/api/metrics", tags=["metrics"])
app.include_router(export.router,  prefix="/api/export",  tags=["export"])
app.include_router(records.router, prefix="/api/records", tags=["records"])
app.include_router(streams.router, prefix="/api/streams", tags=["streams"])
app.include_router(ws_router,      prefix="/ws",          tags=["websocket"])

# ── Global exception handler ──────────────────────────────────────
@app.exception_handler(Exception)
async def _global_handler(request: Request, exc: Exception) -> JSONResponse:
    log.error("Unhandled error: %s", exc, exc_info=True)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok"}
