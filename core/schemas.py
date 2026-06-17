"""
backend_external/core/schemas.py
─────────────────────────────────────────────────────────
Modelos compartidos (eliminando duplicados)
"""

from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Optional, List


class FrameData(BaseModel):
    """Frame enviado desde servidor local"""
    model_config = ConfigDict(extra="forbid")

    camera_id: str = Field(min_length=1)
    timestamp: float
    frame_base64: str = Field(min_length=1)
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class IngestFramesRequest(BaseModel):
    """Request de ingesta de frames"""
    model_config = ConfigDict(extra="forbid")

    frames: List[FrameData]
    server_id: str = Field(min_length=1)
    timestamp: str


class AlertData(BaseModel):
    """Alerta generada"""
    model_config = ConfigDict(extra="forbid")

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
    """Metadatos no sensibles de cámara en el backend central"""
    model_config = ConfigDict(extra="forbid")

    id: str
    external_id: str
    name: str
    server_id: str
    location: str
    status: str
    fps: int
    resolution: str


class ServerStatus(BaseModel):
    """Estado del servidor local"""
    model_config = ConfigDict(extra="forbid")

    server_id: str
    status: str
    last_heartbeat: datetime
    frames_processed: int
    alerts_triggered: int
