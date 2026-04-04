"""
services/api/ws/live_feed.py
─────────────────────────────
WebSocket endpoint that fans out real-time events to all connected clients.

Architecture:
  • One background task per channel subscribes to Redis pub/sub.
  • A ConnectionManager broadcasts messages to all active WebSocket connections.
  • Clients authenticate with JWT via query param.

Channels:
  channel:alerts        → new alert events
  channel:camera_state  → camera online/offline changes
  channel:detections    → raw detection events (optional, for debug UI)

URL: ws://<host>/ws/live?token=<jwt>
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from jose import JWTError, jwt

from routers.auth import SECRET_KEY, ALGORITHM

log = logging.getLogger("ws.live_feed")
router = APIRouter()

SUBSCRIBED_CHANNELS = [
    "channel:alerts",
    "channel:camera_state",
]


class ConnectionManager:
    """Thread-safe registry of active WebSocket connections."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._connections.add(ws)
        log.info("WS client connected — total: %d", len(self._connections))

    def disconnect(self, ws: WebSocket) -> None:
        self._connections.discard(ws)
        log.info("WS client disconnected — total: %d", len(self._connections))

    async def broadcast(self, message: str) -> None:
        dead: set[WebSocket] = set()
        for ws in self._connections:
            try:
                await ws.send_text(message)
            except Exception:
                dead.add(ws)
        for ws in dead:
            self._connections.discard(ws)


# Global manager — shared across all WS connections in this process
manager = ConnectionManager()
_subscriber_started = False


async def _start_redis_subscriber(redis) -> None:
    """Background task: subscribes to Redis channels and broadcasts to WS clients."""
    global _subscriber_started
    if _subscriber_started:
        return
    _subscriber_started = True

    pubsub = redis.client.pubsub()
    await pubsub.subscribe(*SUBSCRIBED_CHANNELS)
    log.info("Redis pub/sub subscribed: %s", SUBSCRIBED_CHANNELS)

    async for message in pubsub.listen():
        if message["type"] != "message":
            continue
        try:
            raw = message["data"]
            # Re-wrap with channel info so the frontend knows the event type
            channel = message["channel"]
            event_type = channel.split(":")[-1]   # "alerts" | "camera_state"
            payload = json.dumps({"type": event_type, "data": json.loads(raw)})
            await manager.broadcast(payload)
        except Exception as exc:
            log.error("WS broadcast error: %s", exc)


@router.websocket("/live")
async def websocket_live(
    ws: WebSocket,
    token: str = Query(..., description="JWT token para autenticación"),
):
    """Conexión WebSocket para eventos en tiempo real: nuevas alertas y cambios de estado de cámaras. Incluir token en query param."""
    try:
        jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        await ws.close(code=4001)
        return

    redis = ws.app.state.redis

    # Start the Redis subscriber once per process lifetime
    asyncio.create_task(_start_redis_subscriber(redis))

    await manager.connect(ws)
    try:
        # Keep connection alive — client may send pings
        while True:
            try:
                await asyncio.wait_for(ws.receive_text(), timeout=30.0)
            except asyncio.TimeoutError:
                await ws.send_text(json.dumps({"type": "ping"}))
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(ws)
