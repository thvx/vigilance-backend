"""
Abstract base classes for service boundaries.

These define the contracts between modules. When a module is
extracted to its own service, it implements the same interface
over HTTP/gRPC instead of in-process calls.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class FrameIngestionPort(ABC):
    @abstractmethod
    async def ingest_frames(self, frames: list[dict], server_id: str) -> tuple[int, int]:
        ...


class AlertCreationPort(ABC):
    @abstractmethod
    async def create_alert(
        self,
        camera_id: str,
        alert_type: str,
        confidence: float,
        severity: str,
        description: str,
        metadata: dict | None = None,
        clip_url: str | None = None,
        thumbnail_url: str | None = None,
    ) -> Any:
        ...


class ClassificationPort(ABC):
    @abstractmethod
    def feed_frame(
        self,
        camera_id: str,
        jpeg_bytes: bytes,
        timestamp: float,
        width: int,
        height: int,
    ) -> None:
        ...
