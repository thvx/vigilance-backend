"""
AI engine types shared across classifier, pipeline and routers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class CrimeType(str, Enum):
    ARMED_THREAT = "armed_threat"
    ROBBERY = "robbery"
    ASSAULT = "assault"
    VANDALISM = "vandalism"
    INTRUSION = "intrusion"
    SUSPICIOUS = "suspicious"


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


CRIME_SEVERITY: dict[CrimeType, Severity] = {
    CrimeType.ARMED_THREAT: Severity.CRITICAL,
    CrimeType.ROBBERY: Severity.HIGH,
    CrimeType.ASSAULT: Severity.HIGH,
    CrimeType.VANDALISM: Severity.MEDIUM,
    CrimeType.INTRUSION: Severity.MEDIUM,
    CrimeType.SUSPICIOUS: Severity.LOW,
}


@dataclass
class ClassificationResult:
    crime_type: CrimeType
    severity: Severity = field(init=False)
    confidence: float = 0.0
    raw_label: str = ""
    model_used: str = ""

    def __post_init__(self):
        self.severity = CRIME_SEVERITY[self.crime_type]


# LSTM classes (anomaly_detection_lima v2.0.0) — output order matters,
# must match dataset.class_to_idx used at training time.
LSTM_CLASSES = ["Normal", "Violencia", "Robo", "Incidentes"]

LSTM_TO_CRIME: dict[str, CrimeType | None] = {
    "Normal": None,
    "Violencia": CrimeType.ASSAULT,
    "Robo": CrimeType.ROBBERY,
    # "Incidentes" consolidates Vandalismo/Arson/RoadAccidents at training time
    "Incidentes": CrimeType.VANDALISM,
}
