from __future__ import annotations

import logging
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Body, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response as FastAPIResponse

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
# 📸 MAPEO CAM IDs → NVR Hikvision real
# CAM-001..CAM-005 → canales 1..5 del NVR
# ─────────────────────────────────────────────
CAM_ID_MAP = {
    "CAM-001": {"ip": "192.168.18.162", "channel": 1},
    "CAM-002": {"ip": "192.168.18.162", "channel": 2},
    "CAM-003": {"ip": "192.168.18.162", "channel": 3},
    "CAM-004": {"ip": "192.168.18.162", "channel": 4},
    "CAM-005": {"ip": "192.168.18.162", "channel": 5},
}

HIK_USER = "admin"
HIK_PASS = "Esecu2024"

# ─────────────────────────────────────────────
# 🚀 LIFESPAN
# ─────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("🚀 API iniciada (modo mock estable)")
    yield
    log.info("🛑 API detenida")

# ─────────────────────────────────────────────
# ⚡ CREAR APP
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
# 📦 ROUTERS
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
# 📸 CAMERA SNAPSHOT (proxy ISAPI Hikvision)
# ─────────────────────────────────────────────
@app.get("/api/cameras/{camera_id}/snapshot", tags=["cameras"])
async def camera_snapshot(camera_id: str):
    cam = CAM_ID_MAP.get(camera_id)
    if not cam:
        return FastAPIResponse(status_code=404)
    try:
        import requests
        from requests.auth import HTTPDigestAuth
        url = (
            f"http://{cam['ip']}/ISAPI/Streaming"
            f"/channels/{cam['channel']}01/picture"
        )
        resp = requests.get(
            url,
            auth=HTTPDigestAuth(HIK_USER, HIK_PASS),
            timeout=3,
        )
        if resp.status_code == 200:
            return FastAPIResponse(
                content=resp.content,
                media_type="image/jpeg",
                headers={"Cache-Control": "no-store"},
            )
        log.warning("ISAPI returned %d for %s", resp.status_code, camera_id)
        return FastAPIResponse(status_code=502)
    except Exception as e:
        log.error("Snapshot error [%s]: %s", camera_id, e)
        return FastAPIResponse(status_code=500)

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