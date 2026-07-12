"""
WebSocket hub — parallel broadcast to connected clients.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from datetime import datetime, timezone
from typing import Dict, Set

from fastapi import WebSocket

log = logging.getLogger("websocket_hub")


class WebSocketHub:

    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}
        self.subscriptions: Dict[str, Set[str]] = {}

    async def connect(self, websocket: WebSocket, client_id: str):
        await websocket.accept()
        self.active_connections[client_id] = websocket
        self.subscriptions[client_id] = set()
        log.info("Cliente WebSocket conectado: %s", client_id)
        await websocket.send_json({
            "type": "connected",
            "client_id": client_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

    async def disconnect(self, client_id: str):
        self.active_connections.pop(client_id, None)
        self.subscriptions.pop(client_id, None)
        log.info("Cliente WebSocket desconectado: %s", client_id)

    async def _send_safe(self, client_id: str, ws: WebSocket, message: dict, timeout: float) -> bool:
        try:
            await asyncio.wait_for(ws.send_json(message), timeout=timeout)
            return True
        except Exception:
            return False

    async def _broadcast(
        self,
        message: dict,
        *,
        camera_id: str | None = None,
        timeout: float = 1.0,
    ) -> int:
        if not self.active_connections:
            return 0

        targets: list[tuple[str, WebSocket]] = []
        for cid, ws in list(self.active_connections.items()):
            if camera_id is None or camera_id in self.subscriptions.get(cid, set()):
                targets.append((cid, ws))

        if not targets:
            return 0

        results = await asyncio.gather(
            *(self._send_safe(cid, ws, message, timeout) for cid, ws in targets),
            return_exceptions=True,
        )

        disconnected = []
        sent = 0
        for (cid, _ws), ok in zip(targets, results):
            if ok is True:
                sent += 1
            else:
                disconnected.append(cid)

        for cid in disconnected:
            await self.disconnect(cid)

        return sent

    async def broadcast_alert(self, alert_data: dict, camera_id: str | None = None):
        message = {
            "type": "alert",
            "data": alert_data,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }
        sent = await self._broadcast(message, camera_id=camera_id, timeout=1.0)
        log.info("Alerta broadcast enviada a %d clientes", sent)

    async def broadcast_frame_update(self, frame_data: dict, camera_id: str):
        message = {
            "type": "frame_update",
            "data": frame_data,
            "camera_id": camera_id,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }
        await self._broadcast(message, camera_id=camera_id, timeout=0.1)

    async def broadcast_pa_command(self, command: dict):
        message = {
            "type": "pa_command",
            "data": command,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }
        await self._broadcast(message, timeout=2.0)

    async def broadcast_status(self, status_data: dict):
        message = {
            "type": "status",
            "data": status_data,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }
        await self._broadcast(message, timeout=1.0)

    def subscribe(self, client_id: str, camera_id: str):
        if client_id in self.subscriptions:
            self.subscriptions[client_id].add(camera_id)

    def unsubscribe(self, client_id: str, camera_id: str):
        if client_id in self.subscriptions:
            self.subscriptions[client_id].discard(camera_id)

    def get_connected_clients(self) -> int:
        return len(self.active_connections)

    def get_subscriptions(self, client_id: str) -> Set[str]:
        return self.subscriptions.get(client_id, set())

    async def handle_client_message(self, client_id: str, data: str):
        try:
            message = json.loads(data)
        except json.JSONDecodeError:
            return

        msg_type = message.get("type")
        camera_id = message.get("camera_id")

        if msg_type == "subscribe_camera" and camera_id:
            self.subscribe(client_id, camera_id)
            await self._send_ack(client_id, msg_type, camera_id)
        elif msg_type == "unsubscribe_camera" and camera_id:
            self.unsubscribe(client_id, camera_id)
            await self._send_ack(client_id, msg_type, camera_id)
        elif msg_type == "clear_subscriptions":
            if client_id in self.subscriptions:
                self.subscriptions[client_id].clear()
            await self._send_ack(client_id, msg_type, None)

    async def _send_ack(self, client_id: str, message_type: str, camera_id: str | None):
        ws = self.active_connections.get(client_id)
        if not ws:
            return
        with contextlib.suppress(Exception):
            await ws.send_json({
                "type": "subscription_ack",
                "action": message_type,
                "camera_id": camera_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })


ws_hub = WebSocketHub()
