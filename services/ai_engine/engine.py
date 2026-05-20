"""
AI Engine — VideoMAE HTTP + WebSocket service.

Endpoints:
  WS   /api/ai/ws/classify   → stream frames at up to 30 FPS, receive results in real-time
  POST /api/ai/classify/file → upload MP4/AVI/MOV for classification
  GET  /api/ai/health        → liveness probe

Real-time flow (WebSocket):
  • Client sends binary JPEG frames at up to 30 FPS.
  • Server maintains a sliding window of the last 16 frames.
  • As soon as 16 frames are buffered the inference worker starts.
  • New frames keep updating the buffer while inference runs (non-blocking).
  • Results are pushed to the client as JSON immediately after each inference.
  • On GPU: ~2 classifications/s. On CPU: ~0.3 classifications/s.
"""
from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

import cv2
import numpy as np
from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect

from config import BUFFER_SIZE, CAPTURE_INTERVAL_SEC, MODEL_NAME
from videomae_classifier import VideoMAEClassifier

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("ai_engine")

# No middleware — CORS is handled upstream by nginx (prod) and vite proxy (dev).
# BaseHTTPMiddleware and CORSMiddleware both interfere with Starlette WebSocket routing.
app = FastAPI(
    title="AI Engine — VideoMAE Crime Detection",
    version="2.0.0",
    docs_url="/api/ai/docs",
    redoc_url="/api/ai/redoc",
)

_classifier: Optional[VideoMAEClassifier] = None
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="infer")

ALLOWED_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}


def get_classifier() -> VideoMAEClassifier:
    global _classifier
    if _classifier is None:
        _classifier = VideoMAEClassifier()
    return _classifier


@app.on_event("startup")
async def startup() -> None:
    log.info("Pre-loading VideoMAE model…")
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(_executor, get_classifier)
    log.info("AI Engine ready at port 8001 — WebSocket + HTTP")


# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/api/ai/health")
async def health() -> dict:
    return {"status": "ok", "model": MODEL_NAME, "buffer_size": BUFFER_SIZE}


# ── WebSocket — real-time streaming at up to 30 FPS ──────────────────────────

@app.websocket("/api/ai/ws/classify")
async def ws_classify(websocket: WebSocket) -> None:
    await websocket.accept()
    log.info("WS client connected")

    buf: deque[np.ndarray] = deque(maxlen=BUFFER_SIZE)
    clf = get_classifier()
    _inferring = False          # True while an inference task is running
    _frames_received = 0        # total frames since connection

    async def _infer_and_send() -> None:
        nonlocal _inferring
        frames_snapshot = list(buf)   # snapshot; buf keeps receiving frames
        loop = asyncio.get_event_loop()
        try:
            result = await loop.run_in_executor(
                _executor, clf.classify_frames, frames_snapshot
            )
            result["status"] = "ready"
            result["frames_received"] = _frames_received
            await websocket.send_json(result)
        except Exception as exc:
            log.error("WS inference error: %s", exc)
        finally:
            _inferring = False

    try:
        async for raw in websocket.iter_bytes():
            _frames_received += 1

            # Decode JPEG binary frame
            nparr = np.frombuffer(raw, np.uint8)
            frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
            if frame is None:
                continue

            buf.append(frame)
            n = len(buf)

            if n < BUFFER_SIZE:
                # Warm-up: tell client how far along the buffer is
                await websocket.send_json({
                    "status": "buffering",
                    "frames_collected": n,
                    "frames_needed": BUFFER_SIZE,
                    "frames_received": _frames_received,
                })
            elif not _inferring:
                # Buffer full — fire inference without blocking the receive loop
                _inferring = True
                asyncio.create_task(_infer_and_send())

    except WebSocketDisconnect:
        log.info("WS client disconnected after %d frames", _frames_received)
    except Exception as exc:
        log.error("WS session error: %s", exc)


# ── File upload endpoint ──────────────────────────────────────────────────────

@app.post("/api/ai/classify/file")
async def classify_file(file: UploadFile = File(...)) -> dict:
    filename = file.filename or ""
    suffix = os.path.splitext(filename)[1].lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            400,
            f"Formato no soportado. Usa: {', '.join(ALLOWED_EXTENSIONS)}",
        )

    content = await file.read()
    if not content:
        raise HTTPException(400, "El archivo está vacío.")

    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(_executor, _process_video, content, suffix)

    if "error" in result:
        raise HTTPException(422, result["error"])
    return result


def _process_video(content: bytes, suffix: str) -> dict:
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    try:
        frames = _extract_frames(tmp_path)
        if not frames:
            return {"error": "No se pudieron extraer frames del video. Verifica el formato."}
        if len(frames) < BUFFER_SIZE:
            return {
                "error": (
                    f"Video muy corto. Se extrajeron {len(frames)} frames "
                    f"pero se necesitan {BUFFER_SIZE}."
                )
            }
        clf = get_classifier()
        result = clf.classify_frames(frames)
        result["status"] = "ready"
        return result
    finally:
        os.unlink(tmp_path)


def _extract_frames(video_path: str) -> list[np.ndarray]:
    """Extract BUFFER_SIZE frames evenly distributed across the video."""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return []

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    # 1 frame every CAPTURE_INTERVAL_SEC seconds
    step = max(1, int(fps * CAPTURE_INTERVAL_SEC))

    # If video too short, distribute evenly
    if total_frames > 0 and (total_frames // step) < BUFFER_SIZE:
        step = max(1, total_frames // BUFFER_SIZE)

    frames: list[np.ndarray] = []
    idx = 0
    while len(frames) < BUFFER_SIZE:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ret, frame = cap.read()
        if not ret:
            break
        frames.append(frame)
        idx += step

    cap.release()
    return frames
