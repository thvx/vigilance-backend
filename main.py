"""
backend_external/main.py
═════════════════════════════════════════════════════════════════════
Backend Externo (Cloud) - API Central

Recibe frames del servidor local, procesa con AI Engine,
genera alertas y expone WebSocket a clientes.

Deployment: Render, Railway, GCP Cloud Run, AWS, etc.
"""

from __future__ import annotations

import logging
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, WebSocket, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import text
import uvicorn

from config import settings
from database import engine, async_session, get_db
from models import Base
from routers import ingest, alerts, cameras, records, auth, frontend
from websocket_hub import ws_hub

# ── Logging ──────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s"
)
log = logging.getLogger("backend_external")

# ── Lifespan ─────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup y shutdown"""
    log.info("═" * 60)
    log.info("  Backend Externo - Vigilancia Distribuida")
    log.info("═" * 60)
    
    # Crear tablas
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE cameras ADD COLUMN IF NOT EXISTS location VARCHAR"))
    
    log.info("✓ Base de datos inicializada")

    from seed_data import seed_initial_data
    async with async_session() as session:
        await seed_initial_data(session)
    log.info("✓ Datos iniciales cargados")
    
    # Inicializar cache (Redis)
    from core.cache import init_cache, close_cache
    try:
        await init_cache(settings.REDIS_URL)
        log.info("✓ Cache Redis inicializado")
    except Exception as e:
        log.warning(f"⚠ Cache Redis no disponible: {e}")
    
    yield
    
    log.info("Cerrando conexiones...")
    await close_cache()
    await engine.dispose()


# ── FastAPI App ──────────────────────────────────────────────────────

app = FastAPI(
    title="Vigilancia Distribuida - Backend Central",
    description="API Central para Sistema de Vigilancia con Servidores Locales",
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    lifespan=lifespan,
)

# ── CORS ─────────────────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ──────────────────────────────────────────────────────────

app.include_router(auth.router, prefix="/api/v1/auth", tags=["auth"])
app.include_router(auth.router, prefix="/api/auth", tags=["auth-compat"])
app.include_router(ingest.router, prefix="/api/v1/ingest", tags=["ingest"])
app.include_router(cameras.router, prefix="/api/v1/cameras", tags=["cameras"])
app.include_router(alerts.router, prefix="/api/v1/alerts", tags=["alerts"])
app.include_router(records.router, prefix="/api/v1/records", tags=["records"])
app.include_router(frontend.router, prefix="/api", tags=["frontend-compat"])

# ── Health Check ─────────────────────────────────────────────────────

@app.get("/health", tags=["system"])
async def health_check():
    """Verificar estado del backend"""
    return {
        "status": "ok",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": "backend_external"
    }

# ── WebSocket ────────────────────────────────────────────────────────

@app.websocket("/ws/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str):
    """
    WebSocket para alertas en tiempo real y estado de cámaras
    
    Conectar con: ws://api.vigilance.com/ws/client_123
    """
    await ws_hub.connect(websocket, client_id)
    try:
        while True:
            data = await websocket.receive_text()
            await ws_hub.handle_client_message(client_id, data)
    except Exception as e:
        log.error(f"WebSocket error para {client_id}: {e}")
    finally:
        await ws_hub.disconnect(client_id)

# ── Info ─────────────────────────────────────────────────────────────

@app.get("/api/v1/info", tags=["system"])
async def info():
    """Información del backend"""
    return {
        "name": "Vigilancia Distribuida - Backend Central",
        "version": "1.0.0",
        "endpoints": {
            "ingest": "/api/v1/ingest/frames (recibe frames del servidor local)",
            "cameras": "/api/v1/cameras (gestión de cámaras)",
            "alerts": "/api/v1/alerts (alertas generadas)",
            "records": "/api/v1/records (histórico)",
            "websocket": "ws://api.vigilance.com/ws/{client_id} (alertas en tiempo real)",
            "docs": "/api/docs (Swagger UI)"
        },
        "authentication": "Bearer Token (JWT)",
        "architecture": {
            "local_servers": "Capturan frames de cámaras",
            "central_backend": "Procesa AI, genera alertas",
            "frontend": "Se conecta a este backend"
        }
    }

# ── Métricas ─────────────────────────────────────────────────────────

@app.get("/api/v1/metrics", tags=["system"])
async def get_metrics():
    """Obtener métricas de performance en tiempo real"""
    from core.metrics import metrics
    
    return {
        "status": "ok",
        "metrics": metrics.get_stats(),
        "timestamp": datetime.now(timezone.utc).isoformat()
    }

# ── Main ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(settings.PORT),
        log_level="info"
    )
