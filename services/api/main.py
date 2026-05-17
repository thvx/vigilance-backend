from __future__ import annotations

import logging
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Body, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# ─────────────────────────────────────────────
# 📦 MOCK DATA
# ─────────────────────────────────────────────
from mock_data import (
    generate_mock_cameras,
    generate_mock_alerts,
    generate_mock_prediction
)

# ─────────────────────────────────────────────
# ⚠️ Middleware opcional
# ─────────────────────────────────────────────
try:
    from middleware.security import (
        SecurityHeadersMiddleware,
        RequestLoggingMiddleware
    )
    USE_MIDDLEWARE = True
except Exception:
    USE_MIDDLEWARE = False

# ─────────────────────────────────────────────
# 📝 LOGGING
# ─────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

log = logging.getLogger("api")

# ─────────────────────────────────────────────
# 🚀 LIFESPAN
# ─────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("🚀 API iniciada (modo mock estable)")
    yield
    log.info("🛑 API detenida")

# ─────────────────────────────────────────────
# ⚡ CREAR APP (PRIMERO)
# ─────────────────────────────────────────────
app = FastAPI(
    title="Sistema de Vigilancia Municipal",
    version="2.3.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    lifespan=lifespan,
)

# ─────────────────────────────────────────────
# 🌍 CORS
# ─────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─────────────────────────────────────────────
# 🔐 MIDDLEWARE
# ─────────────────────────────────────────────
if USE_MIDDLEWARE:
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestLoggingMiddleware)

# ─────────────────────────────────────────────
# 📦 ROUTERS (DESPUÉS DE CREAR APP)
# ─────────────────────────────────────────────
try:
    from routers import records
    app.include_router(records.router)
except Exception as e:
    log.warning("No se pudo cargar router records: %s", e)

# ─────────────────────────────────────────────
# 🔐 AUTH
# ─────────────────────────────────────────────
@app.post("/api/auth/login", tags=["auth"])
async def login(data: dict = Body(...)):
    if (
        data.get("username") == "admin"
        and data.get("password") == "1234"
    ):
        return {
            "access_token": "fake-jwt-token-123456",
            "token_type": "bearer",
            "role": "admin"
        }
    return JSONResponse(
        status_code=401,
        content={"detail": "Credenciales incorrectas"}
    )

# ─────────────────────────────────────────────
# 📹 CAMERAS
# ─────────────────────────────────────────────
@app.get("/api/cameras", tags=["cameras"])
async def get_cameras():
    return generate_mock_cameras()

# ─────────────────────────────────────────────
# 🚨 MOCK ALERTS
# ─────────────────────────────────────────────
@app.get("/api/mock-alerts", tags=["alerts"])
async def mock_alerts():
    return generate_mock_alerts(100)

# ─────────────────────────────────────────────
# 🧠 MOCK PREDICTION
# ─────────────────────────────────────────────
@app.get("/api/mock-predict", tags=["ai"])
async def mock_predict():
    return generate_mock_prediction()

# ─────────────────────────────────────────────
# 🚀 WEBSOCKET ALERTS
# ─────────────────────────────────────────────
clients: list[WebSocket] = []

@app.websocket("/ws/alerts")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    if websocket not in clients:
        clients.append(websocket)
    print(f"🟢 Cliente conectado. Total: {len(clients)}")
    try:
        while True:
            await asyncio.sleep(5)
            data = generate_mock_prediction()
            disconnected = []
            for client in clients:
                try:
                    await client.send_json(data)
                except Exception:
                    disconnected.append(client)
            for dc in disconnected:
                if dc in clients:
                    clients.remove(dc)
    except WebSocketDisconnect:
        print("🔌 Cliente desconectado")
    except asyncio.CancelledError:
        print("⚠️ WebSocket cancelado")
    except Exception as e:
        print("❌ Error WS:", e)
    finally:
        if websocket in clients:
            clients.remove(websocket)
        print(f"🔴 Cliente eliminado. Total: {len(clients)}")

# ─────────────────────────────────────────────
# ❤️ HEALTH
# ─────────────────────────────────────────────
@app.get("/api/health")
async def health():
    return {"status": "ok"}

# ─────────────────────────────────────────────
# ❌ ERROR GLOBAL
# ─────────────────────────────────────────────
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    log.error(f"Error: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"}
    )