"""
services/training/features.py
───────────────────────────────
Extrae un vector de features compacto a partir de las detecciones de YOLOv8
por frame. Este vector es el input del CrimeNet (classifier entrenado).

Diseño: 8 features por frame × 10 frames = 80 valores → input de CrimeNet.
Mantenerse compacto es clave para inferencia < 2 segundos.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import numpy as np

WEAPON_CLASSES = {"knife", "scissors"}
BAG_CLASSES    = {"backpack", "handbag", "suitcase"}
VEHICLE_CLASSES= {"car", "motorcycle", "truck", "bus"}

N_FEATURES = 8   # debe coincidir con config.n_frame_features


@dataclass
class FrameFeatures:
    """Features de un frame único extraídas desde detecciones YOLO."""
    person_count:   float   # número de personas detectadas (normalizado /10)
    has_weapon:     float   # 1.0 si se detectó arma, 0.0 si no
    has_bag:        float   # 1.0 si se detectó bolso/mochila
    has_vehicle:    float   # 1.0 si se detectó vehículo
    max_confidence: float   # confianza máxima de cualquier detección
    avg_confidence: float   # confianza promedio de todas las detecciones
    cluster_score:  float   # grado de aglomeración de personas (0-1)
    bbox_area_avg:  float   # área promedio de bboxes de personas (0-1)

    def to_numpy(self) -> np.ndarray:
        return np.array([
            self.person_count,
            self.has_weapon,
            self.has_bag,
            self.has_vehicle,
            self.max_confidence,
            self.avg_confidence,
            self.cluster_score,
            self.bbox_area_avg,
        ], dtype=np.float32)

    @staticmethod
    def zero() -> "FrameFeatures":
        return FrameFeatures(0, 0, 0, 0, 0, 0, 0, 0)


def extract_frame_features(detections: list[dict]) -> FrameFeatures:
    """
    Convierte la lista de detecciones de un frame (output de ObjectDetector)
    en un FrameFeatures normalizado.

    Args:
        detections: [{"class_name": str, "confidence": float, "bbox": [x1,y1,x2,y2]}, ...]
    """
    if not detections:
        return FrameFeatures.zero()

    classes   = {d["class_name"] for d in detections}
    persons   = [d for d in detections if d["class_name"] == "person"]
    confs     = [d["confidence"] for d in detections]

    person_count   = min(len(persons) / 10.0, 1.0)   # normalizado, cap en 1
    has_weapon     = 1.0 if WEAPON_CLASSES & classes else 0.0
    has_bag        = 1.0 if BAG_CLASSES & classes else 0.0
    has_vehicle    = 1.0 if VEHICLE_CLASSES & classes else 0.0
    max_confidence = max(confs)
    avg_confidence = sum(confs) / len(confs)
    cluster_score  = _cluster_score(persons)
    bbox_area_avg  = _avg_person_area(persons)

    return FrameFeatures(
        person_count   = person_count,
        has_weapon     = has_weapon,
        has_bag        = has_bag,
        has_vehicle    = has_vehicle,
        max_confidence = max_confidence,
        avg_confidence = avg_confidence,
        cluster_score  = cluster_score,
        bbox_area_avg  = bbox_area_avg,
    )


def _cluster_score(persons: list[dict]) -> float:
    """
    Retorna el IoU máximo entre pares de personas (indica contacto físico / pelea).
    0 = personas separadas, 1 = personas completamente superpuestas.
    """
    if len(persons) < 2:
        return 0.0
    max_iou = 0.0
    for i in range(len(persons)):
        for j in range(i + 1, len(persons)):
            iou = _iou(persons[i]["bbox"], persons[j]["bbox"])
            max_iou = max(max_iou, iou)
    return max_iou


def _avg_person_area(persons: list[dict]) -> float:
    """Área promedio de los bounding boxes de personas (bbox coords normalizados 0-1)."""
    if not persons:
        return 0.0
    areas = [
        (b[2] - b[0]) * (b[3] - b[1])
        for d in persons
        if (b := d["bbox"]) is not None
    ]
    return sum(areas) / len(areas) if areas else 0.0


def _iou(a: list[float], b: list[float]) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    union  = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


class TemporalWindow:
    """
    Mantiene una ventana deslizante de los últimos `n_frames` FrameFeatures.
    Usada en inferencia por el classifier para acumular contexto temporal.

    Cuando la ventana no está llena, rellena con ceros al inicio
    para que el modelo siempre reciba exactamente n_frames frames.
    """

    def __init__(self, n_frames: int = 10) -> None:
        self.n_frames = n_frames
        self._window: deque[FrameFeatures] = deque(maxlen=n_frames)

    def push(self, features: FrameFeatures) -> None:
        self._window.append(features)

    def to_numpy(self) -> np.ndarray:
        """Retorna array (n_frames, N_FEATURES). Rellena con ceros si la ventana no está llena."""
        frames = list(self._window)
        pad    = self.n_frames - len(frames)
        arrays = [FrameFeatures.zero().to_numpy()] * pad + [f.to_numpy() for f in frames]
        return np.stack(arrays, axis=0).astype(np.float32)   # (n_frames, N_FEATURES)

    def is_ready(self) -> bool:
        """True cuando la ventana tiene al menos n_frames//2 frames (no espera llenado completo)."""
        return len(self._window) >= self.n_frames // 2

    def reset(self) -> None:
        self._window.clear()
