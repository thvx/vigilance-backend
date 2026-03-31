"""
services/ai_engine/classifier.py
──────────────────────────────────
Rule-based crime classifier that maps detection results to CrimeType.

In production, replace _classify_rules() with a trained model
(e.g. a small MLP or SVM trained on your annotated dataset).
The interface (classify method) stays the same.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from shared.schemas import CrimeType

log = logging.getLogger(__name__)


@dataclass
class ClassificationResult:
    crime_type: CrimeType
    confidence: float
    matched_rule: str


class CrimeClassifier:
    """
    Classifies a list of detections into a CrimeType.

    Rules are evaluated in priority order (highest severity first).
    Returns None if no rule matches (frame is benign).
    """

    def classify(self, detections: list[dict]) -> ClassificationResult | None:
        if not detections:
            return None

        class_names  = {d["class_name"] for d in detections}
        person_count = sum(1 for d in detections if d["class_name"] == "person")
        avg_conf     = sum(d["confidence"] for d in detections) / len(detections)

        return self._classify_rules(class_names, person_count, avg_conf, detections)

    # ── Rule engine (replace with ML model in production) ─────────
    @staticmethod
    def _classify_rules(
        class_names:  set[str],
        person_count: int,
        avg_conf:     float,
        detections:   list[dict],
    ) -> ClassificationResult | None:

        # Priority 1 — Armed threat (knife/scissors + person)
        weapons = {"knife", "scissors"} & class_names
        if weapons and person_count >= 1:
            return ClassificationResult(
                crime_type=CrimeType.ARMED_THREAT,
                confidence=min(avg_conf + 0.1, 0.99),
                matched_rule=f"weapon+person ({weapons})",
            )

        # Priority 2 — Robbery (person grabbing bag/luggage)
        bags = {"backpack", "handbag", "suitcase"} & class_names
        if bags and person_count >= 2:
            max_conf = max(d["confidence"] for d in detections)
            if max_conf > 0.7:
                return ClassificationResult(
                    crime_type=CrimeType.ROBBERY,
                    confidence=avg_conf,
                    matched_rule="multiple_persons+bag",
                )

        # Priority 3 — Assault (crowd of 3+ persons in tight cluster)
        if person_count >= 3:
            if _persons_clustered(detections):
                return ClassificationResult(
                    crime_type=CrimeType.ASSAULT,
                    confidence=avg_conf * 0.9,
                    matched_rule="person_cluster>=3",
                )

        # Priority 4 — Intrusion (lone person, off-hours would be added via schedule)
        if person_count == 1 and avg_conf > 0.75:
            return ClassificationResult(
                crime_type=CrimeType.INTRUSION,
                confidence=avg_conf * 0.8,
                matched_rule="lone_person_high_conf",
            )

        # Priority 5 — Suspicious activity (any person at low confidence)
        if person_count >= 1 and avg_conf > 0.55:
            return ClassificationResult(
                crime_type=CrimeType.SUSPICIOUS,
                confidence=avg_conf * 0.7,
                matched_rule="person_detected",
            )

        return None


def _persons_clustered(detections: list[dict], overlap_threshold: float = 0.3) -> bool:
    """
    Returns True if at least two person bounding boxes overlap significantly,
    suggesting physical contact / confrontation.
    """
    persons = [d for d in detections if d["class_name"] == "person"]
    for i in range(len(persons)):
        for j in range(i + 1, len(persons)):
            if _iou(persons[i]["bbox"], persons[j]["bbox"]) > overlap_threshold:
                return True
    return False


def _iou(a: list[float], b: list[float]) -> float:
    """Intersection-over-Union of two normalized bboxes [x1,y1,x2,y2]."""
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    intersection = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    union = area_a + area_b - intersection
    return intersection / union if union > 0 else 0.0
