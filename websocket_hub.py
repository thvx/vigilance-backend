"""
backend_external/websocket_hub.py
─────────────────────────────────────────────────────────
WebSocket Hub para alertas en tiempo real a clientes

- Broadcast rápido a múltiples clientes
- Manejo eficiente de conexiones
- Recuperación automática de desconexiones
"""

import logging
import json
import asyncio
from typing import Dict, Set
from datetime import datetime, timezone

from fastapi import WebSocket

log = logging.getLogger("websocket_hub")


class WebSocketHub:
    """Gestor de conexiones WebSocket"""
    
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}
        self.subscriptions: Dict[str, Set[str]] = {}  # client_id -> set of camera_ids
        self.message_queue: asyncio.Queue = asyncio.Queue()
    
    async def connect(self, websocket: WebSocket, client_id: str):
        """Aceptar nueva conexión WebSocket"""
        await websocket.accept()
        self.active_connections[client_id] = websocket
        self.subscriptions[client_id] = set()
        
        log.info(f"✓ Cliente WebSocket conectado: {client_id}")
        
        # Enviar confirmación de conexión
        await websocket.send_json({
            "type": "connected",
            "client_id": client_id,
            "timestamp": datetime.now(timezone.utc).isoformat()
        })
    
    async def disconnect(self, client_id: str):
        """Desconectar cliente"""
        if client_id in self.active_connections:
            del self.active_connections[client_id]
        if client_id in self.subscriptions:
            del self.subscriptions[client_id]
        
        log.info(f"✗ Cliente WebSocket desconectado: {client_id}")
    
    async def broadcast_alert(self, alert_data: dict, camera_id: str = None):
        """
        Enviar alerta a todos los clientes suscritos (⚡ RÁPIDO)
        
        Si camera_id es None, enviar a todos
        """
        message = {
            "type": "alert",
            "data": alert_data,
            "sent_at": datetime.now(timezone.utc).isoformat()
        }
        
        disconnected = []
        sent_count = 0
        
        for client_id, ws in self.active_connections.items():
            # Verificar si cliente está suscrito a esta cámara
            if camera_id is None or camera_id in self.subscriptions.get(client_id, set()):
                try:
                    # Envío no bloqueante
                    await asyncio.wait_for(
                        ws.send_json(message),
                        timeout=1.0
                    )
                    sent_count += 1
                except asyncio.TimeoutError:
                    log.warning(f"⏱ Timeout enviando a {client_id}")
                    disconnected.append(client_id)
                except Exception as e:
                    log.debug(f"Error enviando a {client_id}: {e}")
                    disconnected.append(client_id)
        
        # Limpiar conexiones muertas
        for client_id in disconnected:
            await self.disconnect(client_id)
        
        log.info(f"📢 Alerta broadcast enviada a {sent_count} clientes")
    
    async def broadcast_frame_update(self, frame_data: dict, camera_id: str):
        """
        Enviar actualización de frame a clientes (⚡ PARA STREAMING EN VIVO)
        """
        message = {
            "type": "frame_update",
            "data": frame_data,
            "camera_id": camera_id,
            "sent_at": datetime.now(timezone.utc).isoformat()
        }
        
        disconnected = []
        sent_count = 0
        
        for client_id, ws in self.active_connections.items():
            if camera_id in self.subscriptions.get(client_id, set()):
                try:
                    await asyncio.wait_for(
                        ws.send_json(message),
                        timeout=0.5  # Más estricto para frames
                    )
                    sent_count += 1
                except Exception as e:
                    log.debug(f"Frame broadcast error a {client_id}: {e}")
                    disconnected.append(client_id)
        
        for client_id in disconnected:
            await self.disconnect(client_id)
    
    async def broadcast_status(self, status_data: dict):
        """Enviar actualización de estado a todos"""
        message = {
            "type": "status",
            "data": status_data,
            "sent_at": datetime.now(timezone.utc).isoformat()
        }
        
        disconnected = []
        
        for client_id, ws in self.active_connections.items():
            try:
                await ws.send_json(message)
            except Exception as e:
                log.debug(f"Status broadcast error a {client_id}: {e}")
                disconnected.append(client_id)
        
        for client_id in disconnected:
            await self.disconnect(client_id)
    
    def subscribe(self, client_id: str, camera_id: str):
        """Suscribir cliente a cámara"""
        if client_id in self.subscriptions:
            self.subscriptions[client_id].add(camera_id)
            log.debug(f"{client_id} suscrito a {camera_id}")
    
    def unsubscribe(self, client_id: str, camera_id: str):
        """Desuscribir cliente de cámara"""
        if client_id in self.subscriptions:
            self.subscriptions[client_id].discard(camera_id)
            log.debug(f"{client_id} desuscrito de {camera_id}")
    
    def get_connected_clients(self) -> int:
        """Obtener número de clientes conectados"""
        return len(self.active_connections)
    
    def get_subscriptions(self, client_id: str) -> Set[str]:
        """Obtener cámaras suscritas por cliente"""
        return self.subscriptions.get(client_id, set())
