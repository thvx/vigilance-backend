"""
Backend Central — FastAPI application.

Receives frames from local servers, runs AI classification,
manages alerts with clips, and exposes WebSocket + REST API.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from jose import jwt
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
import uvicorn

from config import settings
from database import engine, async_session
from models import Base
from routers import ingest, alerts, cameras, records, auth, frontend, speakers
from routers import ai as ai_router
from websocket_hub import ws_hub

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
log = logging.getLogger("backend")


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("Backend Central iniciando...")

    if settings.ENVIRONMENT == "development":
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        log.info("Base de datos inicializada (create_all — solo development)")
    else:
        log.info("Produccion: ejecutar 'alembic upgrade head' antes de iniciar")

    from seed_data import seed_initial_data
    async with async_session() as session:
        await seed_initial_data(session)
    log.info("Datos iniciales cargados")

    from core.cache import init_cache, close_cache
    try:
        await init_cache(settings.REDIS_URL)
        log.info("Cache Redis inicializado")
    except Exception as e:
        log.warning("Cache Redis no disponible: %s", e)

    from core.events import init_event_bus, start_listening, close_event_bus, subscribe
    try:
        await init_event_bus(settings.REDIS_URL)
        from services.alert_service import handle_anomaly_event
        subscribe("vigilance:anomaly_detected", handle_anomaly_event)
        await start_listening()
        log.info("Event bus Redis inicializado")
    except Exception as e:
        log.warning("Event bus no disponible: %s", e)

    from services.ai_engine.pipeline import ai_pipeline
    try:
        await ai_pipeline.initialize(settings)
        log.info("AI Pipeline inicializado")
    except Exception as e:
        log.warning("AI Pipeline no disponible: %s", e)

    yield

    log.info("Cerrando conexiones...")
    await ai_pipeline.shutdown()
    from core.events import close_event_bus
    await close_event_bus()
    await close_cache()
    await engine.dispose()


app = FastAPI(
    title="Vigilancia Distribuida - Backend Central",
    version="2.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    lifespan=lifespan,
)

app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Static files for clips/thumbnails ────────────────────────────

clips_dir = Path(settings.AI_CLIPS_DIR)
clips_dir.mkdir(parents=True, exist_ok=True)
app.mount("/media/clips", StaticFiles(directory=str(clips_dir)), name="clips")

# ── Public snapshot (no auth — used by <img> tags) ──────────────

from fastapi import Response as FastAPIResponse

@app.get("/api/cameras/{camera_id}/snapshot.jpg", tags=["cameras"])
@app.get("/api/v1/cameras/{camera_id}/snapshot.jpg", tags=["cameras"])
async def public_camera_snapshot(camera_id: str):
    from services.live_frame_store import live_frame_store
    frame = live_frame_store.get_latest(camera_id)
    if not frame:
        return FastAPIResponse(status_code=404)
    return FastAPIResponse(
        content=frame.jpeg_bytes,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store, max-age=0"},
    )

# ── Routers ──────────────────────────────────────────────────────

app.include_router(auth.router, prefix="/api/v1/auth", tags=["auth"])
app.include_router(auth.router, prefix="/api/auth", tags=["auth-compat"])
app.include_router(ingest.router, prefix="/api/v1/ingest", tags=["ingest"])
app.include_router(cameras.router, prefix="/api/v1/cameras", tags=["cameras"])
app.include_router(alerts.router, prefix="/api/v1/alerts", tags=["alerts"])
app.include_router(records.router, prefix="/api/v1/records", tags=["records"])
app.include_router(ai_router.router, prefix="/api/v1/ai", tags=["ai-engine"])
app.include_router(speakers.router, prefix="/api/v1/speakers", tags=["speakers"])
app.include_router(speakers.router, prefix="/api/speakers", tags=["speakers-compat"])
app.include_router(frontend.router, prefix="/api", tags=["frontend-compat"])


# ── Health ───────────────────────────────────────────────────────

@app.get("/health", tags=["system"])
async def health_check():
    from services.ai_engine.pipeline import ai_pipeline
    return {
        "status": "ok",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": "backend_central",
        "ai_engine": ai_pipeline.get_status().get("status", "unknown"),
    }


# ── WebSocket ────────────────────────────────────────────────────

from hmac import compare_digest


def _is_local_server_token(token: str) -> bool:
    return any(compare_digest(token, t) for t in settings.LOCAL_SERVER_TOKENS.values())


@app.websocket("/ws/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str):
    token = websocket.query_params.get("token")
    if token and not _is_local_server_token(token):
        try:
            jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        except Exception:
            await websocket.close(code=4001)
            return
    await ws_hub.connect(websocket, client_id)
    try:
        while True:
            data = await websocket.receive_text()
            await ws_hub.handle_client_message(client_id, data)
    except Exception:
        pass
    finally:
        await ws_hub.disconnect(client_id)


# ── System info ──────────────────────────────────────────────────

@app.get("/api/v1/info", tags=["system"])
async def info():
    return {
        "name": "Vigilancia Distribuida - Backend Central",
        "version": "2.0.0",
        "architecture": "layered (routers → services → repositories)",
        "ai_engine": "YOLO11n + MobileNetV2 + LSTM anomaly classifier",
    }


@app.get("/api/v1/metrics", tags=["system"])
async def get_metrics():
    from core.metrics import metrics
    return {
        "status": "ok",
        "metrics": metrics.get_stats(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ── Frontend SPA (production standalone) ─────────────────────────
# El mount de "/" atrapa todo lo que matchee primero, asi que debe
# registrarse al final: despues de /health, /ws/* y /api/v1/*.

if settings.STATIC_FILES_DIR:
    _spa_dir = Path(settings.STATIC_FILES_DIR)
    if _spa_dir.exists():
        app.mount("/", StaticFiles(directory=str(_spa_dir), html=True), name="spa")


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(settings.PORT), log_level="info")
