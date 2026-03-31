"""
services/alert_engine/correlator.py
─────────────────────────────────────
Groups DetectionEvents from different cameras that refer to the same
incident, based on proximity in time.

Pattern: Sliding time window correlation.
  • Keeps a rolling buffer of recent detections per zone.
  • When a new detection arrives, searches for related detections in the
    same zone within CORRELATION_WINDOW_SECONDS.
"""
from __future__ import annotations

import os
from collections import defaultdict
from datetime import datetime, timezone, timedelta

from shared.schemas import CrimeType, DetectionEvent

CORRELATION_WINDOW = timedelta(
    seconds=int(os.getenv("CORRELATION_WINDOW_SECONDS", "30"))
)

# Camera → zone mapping (loaded from cameras.json by the engine)
_camera_zone: dict[str, str] = {}


def set_camera_zones(cameras: list[dict]) -> None:
    for cam in cameras:
        _camera_zone[cam["id"]] = cam.get("zone", "unknown")


class AlertCorrelator:
    """
    Maintains a sliding-window buffer and finds cameras that detected
    related activity within the correlation window.
    """

    def __init__(self) -> None:
        # zone → list of (timestamp, camera_id, crime_type)
        self._buffer: dict[str, list[tuple[datetime, str, CrimeType]]] = defaultdict(list)

    def get_related_cameras(self, event: DetectionEvent) -> list[str]:
        """
        Returns list of other camera IDs that detected similar activity
        in the same zone within the correlation window.
        """
        ts    = datetime.fromisoformat(event.timestamp)
        zone  = _camera_zone.get(event.camera_id, "unknown")
        cutoff = ts - CORRELATION_WINDOW

        # Evict stale entries
        self._buffer[zone] = [
            (t, cam, ct) for t, cam, ct in self._buffer[zone]
            if t > cutoff
        ]

        # Find related cameras (same zone, same or adjacent severity)
        related = [
            cam for t, cam, ct in self._buffer[zone]
            if cam != event.camera_id and _crimes_related(ct, event.crime_type)
        ]

        # Record this event
        self._buffer[zone].append((ts, event.camera_id, event.crime_type))

        return list(set(related))


def _crimes_related(a: CrimeType, b: CrimeType) -> bool:
    """Two crime types are related if they share the same root category."""
    violent  = {CrimeType.ARMED_THREAT, CrimeType.ASSAULT, CrimeType.ROBBERY}
    property_ = {CrimeType.VANDALISM, CrimeType.INTRUSION}
    for group in (violent, property_):
        if a in group and b in group:
            return True
    return a == b
