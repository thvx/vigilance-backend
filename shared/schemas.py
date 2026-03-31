"""
shared/schemas.py
─────────────────
Canonical event schemas shared across all microservices.
Using dataclasses + msgspec for zero-cost serialization.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


# ─── Redis Stream Keys ─────────────────────────────────────────────
class StreamKey:
    FRAMES       = "stream:frames"        # ingestion  → ai_engine
    DETECTIONS   = "stream:detections"    # ai_engine  → alert_engine
    ALERTS       = "stream:alerts"        # alert_engine → api (WS)
    METRICS      = "stream:metrics"       # ingestion  → api
    CAMERA_STATE = "stream:camera_state"  # ingestion  → api


# ─── Consumer Group Names ──────────────────────────────────────────
class ConsumerGroup:
    AI_ENGINE     = "ai_engine"
    ALERT_ENGINE  = "alert_engine"
    API           = "api_gateway"


# ─── Crime Classification ──────────────────────────────────────────
class CrimeType(str, Enum):
    ARMED_THREAT   = "armed_threat"      # 🔴 Critical
    ROBBERY        = "robbery"           # 🔴 High
    ASSAULT        = "assault"           # 🔴 High
    VANDALISM      = "vandalism"         # 🟠 Medium
    INTRUSION      = "intrusion"         # 🟠 Medium
    SUSPICIOUS     = "suspicious"        # 🟡 Low


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH     = "high"
    MEDIUM   = "medium"
    LOW      = "low"


CRIME_SEVERITY: dict[CrimeType, Severity] = {
    CrimeType.ARMED_THREAT: Severity.CRITICAL,
    CrimeType.ROBBERY:      Severity.HIGH,
    CrimeType.ASSAULT:      Severity.HIGH,
    CrimeType.VANDALISM:    Severity.MEDIUM,
    CrimeType.INTRUSION:    Severity.MEDIUM,
    CrimeType.SUSPICIOUS:   Severity.LOW,
}

PA_AUTO_TRIGGER_SEVERITIES = {Severity.CRITICAL, Severity.HIGH}


# ─── Camera Status ─────────────────────────────────────────────────
class CameraStatus(str, Enum):
    ONLINE  = "online"
    OFFLINE = "offline"
    WARNING = "warning"


# ─── Event Payloads ───────────────────────────────────────────────
@dataclass
class FrameEvent:
    """Published by ingestion workers to FRAMES stream."""
    camera_id:  str
    frame_path: str          # Shared /tmp/frames/<camera_id>/<ts>.jpg
    timestamp:  str          # ISO 8601
    frame_id:   str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass
class Detection:
    """Single object detection within a frame."""
    class_name:  str
    confidence:  float
    bbox:        list[float]   # [x1, y1, x2, y2] normalized 0–1
    track_id:    Optional[int] = None


@dataclass
class DetectionEvent:
    """Published by ai_engine to DETECTIONS stream."""
    camera_id:    str
    frame_id:     str
    frame_path:   str
    timestamp:    str
    crime_type:   CrimeType
    confidence:   float
    detections:   list[Detection]
    severity:     Severity = field(init=False)

    def __post_init__(self) -> None:
        self.severity = CRIME_SEVERITY[self.crime_type]


@dataclass
class AlertEvent:
    """Published by alert_engine to ALERTS stream."""
    alert_id:        str
    camera_id:       str
    camera_name:     str
    location:        str
    crime_type:      CrimeType
    severity:        Severity
    confidence:      float
    timestamp:       str
    clip_url:        Optional[str]
    thumbnail_url:   Optional[str]
    pa_triggered:    bool
    related_cameras: list[str] = field(default_factory=list)


@dataclass
class CameraMetric:
    """Published by ingestion to METRICS stream."""
    camera_id: str
    timestamp: str
    fps:       float
    latency_ms: float
    status:    CameraStatus


@dataclass
class CameraStateEvent:
    """Published when a camera goes online/offline/warning."""
    camera_id: str
    status:    CameraStatus
    timestamp: str
    reason:    Optional[str] = None
