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


# UCF-Crime classes used by the ONNX fallback model
UCF_CLASSES = [
    "Abuse", "Arrest", "Arson", "Assault", "Burglary",
    "Explosion", "Fighting", "NormalVideos", "RoadAccidents",
    "Robbery", "Shooting", "Shoplifting", "Stealing", "Vandalism",
]

UCF_TO_CRIME: dict[str, CrimeType | None] = {
    "Abuse": CrimeType.ASSAULT,
    "Arrest": None,
    "Arson": CrimeType.ARMED_THREAT,
    "Assault": CrimeType.ASSAULT,
    "Burglary": CrimeType.INTRUSION,
    "Explosion": CrimeType.ARMED_THREAT,
    "Fighting": CrimeType.ASSAULT,
    "NormalVideos": None,
    "RoadAccidents": None,
    "Robbery": CrimeType.ROBBERY,
    "Shooting": CrimeType.ARMED_THREAT,
    "Shoplifting": CrimeType.SUSPICIOUS,
    "Stealing": CrimeType.ROBBERY,
    "Vandalism": CrimeType.VANDALISM,
}

# Kinetics-400 labels that map to crime types (VideoMAE output)
KINETICS_CRIME_MAP: dict[str, CrimeType] = {
    "punching person": CrimeType.ASSAULT,
    "punching bag": CrimeType.ASSAULT,
    "kicking person": CrimeType.ASSAULT,
    "slapping": CrimeType.ASSAULT,
    "headbutting": CrimeType.ASSAULT,
    "wrestling": CrimeType.ASSAULT,
    "pushing person": CrimeType.ASSAULT,
    "drop kicking": CrimeType.ASSAULT,
    "choking person": CrimeType.ASSAULT,
    "faceplanting": CrimeType.ASSAULT,
    "fighting": CrimeType.ASSAULT,
    "sword fighting": CrimeType.ARMED_THREAT,
    "shooting": CrimeType.ARMED_THREAT,
    "shooting goal (football)": None,
    "shooting basketball": None,
    "throwing axe": CrimeType.ARMED_THREAT,
    "throwing knife": CrimeType.ARMED_THREAT,
    "breaking": CrimeType.VANDALISM,
    "smashing": CrimeType.VANDALISM,
    "destroying": CrimeType.VANDALISM,
    "picking fruit": None,
    "stealing": CrimeType.ROBBERY,
    "shoplifting": CrimeType.ROBBERY,
}
