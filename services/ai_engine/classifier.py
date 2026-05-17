"""
services/ai_engine/classifier.py
──────────────────────────────────
ONNX-based crime classifier using trained MobileNetV3Small model.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from shared.schemas import CrimeType

log = logging.getLogger(__name__)

UCF_CLASSES = [
    'Abuse', 'Arrest', 'Arson', 'Assault', 'Burglary',
    'Explosion', 'Fighting', 'NormalVideos', 'RoadAccidents',
    'Robbery', 'Shooting', 'Shoplifting', 'Stealing', 'Vandalism'
]

UCF_TO_CRIME_TYPE: dict[str, CrimeType | None] = {
    'Abuse':        CrimeType.ASSAULT,
    'Arrest':       None,
    'Arson':        CrimeType.ARMED_THREAT,
    'Assault':      CrimeType.ASSAULT,
    'Burglary':     CrimeType.INTRUSION,
    'Explosion':    CrimeType.ARMED_THREAT,
    'Fighting':     CrimeType.ASSAULT,
    'NormalVideos': None,
    'RoadAccidents':None,
    'Robbery':      CrimeType.ROBBERY,
    'Shooting':     CrimeType.ARMED_THREAT,
    'Shoplifting':  CrimeType.SUSPICIOUS,
    'Stealing':     CrimeType.ROBBERY,
    'Vandalism':    CrimeType.VANDALISM,
}

IMG_SIZE = (64, 64)
CONFIDENCE_THRESHOLD = 0.4


@dataclass
class ClassificationResult:
    crime_type: CrimeType
    confidence: float
    matched_rule: str


class CrimeClassifier:
    def __init__(self) -> None:
        self._session = None
        self._input_name = None
        self._load_model()

    def _load_model(self) -> None:
        model_path = Path("/models/crime_classifier.onnx")
        if not model_path.exists():
            log.warning("Modelo ONNX no encontrado en %s — usando reglas como fallback", model_path)
            return
        try:
            import onnxruntime as ort
            self._session = ort.InferenceSession(str(model_path))
            self._input_name = self._session.get_inputs()[0].name
            log.info("✅ Modelo ONNX cargado correctamente desde %s", model_path)
        except Exception as e:
            log.error("Error cargando modelo ONNX: %s — usando fallback", e)
            self._session = None

    def classify(self, detections: list[dict], frame: np.ndarray | None = None) -> ClassificationResult | None:
        if self._session is not None and frame is not None:
            return self._classify_with_model(frame)
        return self._classify_rules_fallback(detections)

    def _classify_with_model(self, frame: np.ndarray) -> ClassificationResult | None:
        try:
            img = cv2.resize(frame, IMG_SIZE)
            img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            img = img.astype(np.float32) / 255.0
            img = np.expand_dims(img, axis=0)

            predictions = self._session.run(None, {self._input_name: img})[0][0]
            class_idx = int(np.argmax(predictions))
            confidence = float(predictions[class_idx])
            class_name = UCF_CLASSES[class_idx]

            log.debug("Predicción: %s (%.2f%%)", class_name, confidence * 100)

            if confidence < CONFIDENCE_THRESHOLD:
                return None

            crime_type = UCF_TO_CRIME_TYPE.get(class_name)
            if crime_type is None:
                return None

            return ClassificationResult(
                crime_type=crime_type,
                confidence=confidence,
                matched_rule=f"onnx_model:{class_name}",
            )
        except Exception as e:
            log.error("Error en inferencia ONNX: %s", e)
            return None

    @staticmethod
    def _classify_rules_fallback(detections: list[dict]) -> ClassificationResult | None:
        if not detections:
            return None
        class_names  = {d["class_name"] for d in detections}
        person_count = sum(1 for d in detections if d["class_name"] == "person")
        avg_conf     = sum(d["confidence"] for d in detections) / len(detections)

        weapons = {"knife", "scissors"} & class_names
        if weapons and person_count >= 1:
            return ClassificationResult(
                crime_type=CrimeType.ARMED_THREAT,
                confidence=min(avg_conf + 0.1, 0.99),
                matched_rule=f"fallback:weapon+person ({weapons})",
            )
        if person_count >= 2:
            return ClassificationResult(
                crime_type=CrimeType.ROBBERY,
                confidence=avg_conf,
                matched_rule="fallback:multiple_persons",
            )
        if person_count >= 1 and avg_conf > 0.55:
            return ClassificationResult(
                crime_type=CrimeType.SUSPICIOUS,
                confidence=avg_conf * 0.7,
                matched_rule="fallback:person_detected",
            )
        return None