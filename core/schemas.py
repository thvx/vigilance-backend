"""
backend_external/core/schemas.py
─────────────────────────────────────────────────────────
Modelos compartidos (eliminando duplicados)
"""

from pydantic import BaseModel
from datetime import datetime
from typing import Optional, List


class FrameData(BaseModel):
    """Frame enviado desde servidor local"""
    camera_id: str
    timestamp: float
    frame_base64: str
    width: int
    height: int


class IngestFramesRequest(BaseModel):
    """Request de ingesta de frames"""
    frames: List[FrameData]
    server_id: str
    timestamp: str


class AlertData(BaseModel):
    """Alerta generada"""
    id: str
    camera_id: str
    alert_type: str
    confidence: float
    severity: str
    description: str
    created_at: datetime
    acknowledged: bool = False
    metadata: Optional[dict] = None


class CameraData(BaseModel):
    """Datos de cámara"""
    id: str
    name: str
    location: str
    status: str
    fps: int
    resolution: str


class ServerStatus(BaseModel):
    """Estado del servidor local"""
    server_id: str
    status: str
    last_heartbeat: datetime
    frames_processed: int
    alerts_triggered: int
