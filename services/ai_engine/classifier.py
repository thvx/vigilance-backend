"""
services/ai_engine/classifier.py
──────────────────────────────────
Clasificador de crímenes con dos modos:

  1. Model-based (CrimeNet ONNX): se activa automáticamente si
     MODEL_PATH/crimenet.onnx existe. Usa ventana temporal de N frames
     para clasificar la actividad. Latencia < 5ms por ventana.

  2. Rule-based (fallback): se usa si el modelo ONNX no está disponible.
     Reglas basadas en detecciones del frame actual (sin contexto temporal).

El modo activo se loguea al inicio. Nunca se necesita modificar el código
para cambiar entre modos — solo colocar/eliminar crimenet.onnx.
"""
from __future__ import annotations

import json
import logging
import os
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from shared.schemas import CrimeType

log = logging.getLogger(__name__)

MODEL_PATH   = Path(os.environ.get("MODEL_PATH", "/models"))
ONNX_MODEL   = MODEL_PATH / "crimenet.onnx"
META_FILE    = MODEL_PATH / "crimenet_meta.json"

# Ventana temporal: últimos N frames (debe coincidir con n_frames del modelo)
DEFAULT_N_FRAMES    = 10
DEFAULT_N_FEATURES  = 8


@dataclass
class ClassificationResult:
    crime_type:   CrimeType
    confidence:   float
    matched_rule: str


# ── Feature extraction (espejo de services/training/features.py) ──────────────
# Copiado aquí para no depender del training service en runtime.

_WEAPON_CLASSES  = {"knife", "scissors"}
_BAG_CLASSES     = {"backpack", "handbag", "suitcase"}
_VEHICLE_CLASSES = {"car", "motorcycle", "truck", "bus"}


def _extract_frame_features(detections: list[dict]) -> np.ndarray:
    """Extrae vector de 8 features de las detecciones de un frame."""
    if not detections:
        return np.zeros(DEFAULT_N_FEATURES, dtype=np.float32)

    classes = {d["class_name"] for d in detections}
    persons = [d for d in detections if d["class_name"] == "person"]
    confs   = [d["confidence"] for d in detections]

    person_count   = min(len(persons) / 10.0, 1.0)
    has_weapon     = 1.0 if _WEAPON_CLASSES & classes else 0.0
    has_bag        = 1.0 if _BAG_CLASSES & classes else 0.0
    has_vehicle    = 1.0 if _VEHICLE_CLASSES & classes else 0.0
    max_conf       = max(confs)
    avg_conf       = sum(confs) / len(confs)
    cluster_score  = _cluster_score(persons)
    bbox_area_avg  = _avg_person_area(persons)

    return np.array([
        person_count, has_weapon, has_bag, has_vehicle,
        max_conf, avg_conf, cluster_score, bbox_area_avg,
    ], dtype=np.float32)


def _cluster_score(persons: list[dict]) -> float:
    if len(persons) < 2:
        return 0.0
    max_iou = 0.0
    for i in range(len(persons)):
        for j in range(i + 1, len(persons)):
            max_iou = max(max_iou, _iou(persons[i]["bbox"], persons[j]["bbox"]))
    return max_iou


def _avg_person_area(persons: list[dict]) -> float:
    if not persons:
        return 0.0
    areas = [(b[2] - b[0]) * (b[3] - b[1]) for d in persons if (b := d["bbox"])]
    return sum(areas) / len(areas) if areas else 0.0


def _iou(a: list[float], b: list[float]) -> float:
    ix1 = max(a[0], b[0]); iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2]); iy2 = min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    union  = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


# ── CrimeNet ONNX wrapper ─────────────────────────────────────────────────────

class _CrimeNetONNX:
    """Wraps onnxruntime session para CrimeNet."""

    def __init__(self, onnx_path: Path, meta_path: Path) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = int(os.environ.get("OMP_NUM_THREADS", "4"))
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        self._session = ort.InferenceSession(str(onnx_path), sess_options=opts)

        with open(meta_path) as f:
            meta = json.load(f)

        self.crime_labels = meta["crime_labels"]
        self.n_frames     = meta["n_frames"]
        self.n_features   = meta["n_features"]
        self._window: deque[np.ndarray] = deque(maxlen=self.n_frames)

        log.info(
            "CrimeNet ONNX cargado (v%s, val_acc=%.3f, labels=%s)",
            meta.get("model_version", "?"),
            meta.get("val_accuracy", 0.0),
            self.crime_labels,
        )

    def push(self, detections: list[dict]) -> None:
        """Agrega features del frame actual a la ventana temporal."""
        self._window.append(_extract_frame_features(detections))

    def is_ready(self) -> bool:
        """True cuando la ventana tiene al menos la mitad de frames."""
        return len(self._window) >= self.n_frames // 2

    def predict(self) -> ClassificationResult | None:
        """Corre inferencia sobre la ventana actual. Retorna None si no hay crimen."""
        if not self.is_ready():
            return None

        pad     = self.n_frames - len(self._window)
        arrays  = [np.zeros(self.n_features, dtype=np.float32)] * pad
        arrays += list(self._window)
        x       = np.stack(arrays, axis=0)[np.newaxis]  # (1, n_frames, n_features)

        logits  = self._session.run(["logits"], {"frames": x})[0][0]  # (n_classes,)
        probs   = _softmax(logits)
        idx     = int(np.argmax(probs))
        conf    = float(probs[idx])
        label   = self.crime_labels[idx]

        # Umbral mínimo de confianza para emitir alerta
        if conf < 0.45:
            return None

        try:
            crime_type = CrimeType(label)
        except ValueError:
            log.warning("Label desconocido en ONNX output: %s", label)
            return None

        return ClassificationResult(
            crime_type   = crime_type,
            confidence   = conf,
            matched_rule = f"crimenet_onnx[{label}]",
        )

    def reset(self) -> None:
        self._window.clear()


def _softmax(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - x.max())
    return e / e.sum()


# ── Main classifier (interface pública) ───────────────────────────────────────

class CrimeClassifier:
    """
    Interface pública del clasificador. Transparentemente usa CrimeNet
    si está disponible, o reglas si no lo está.

    Mantiene estado interno (ventana temporal) — una instancia por proceso.
    """

    def __init__(self) -> None:
        self._model: _CrimeNetONNX | None = None

        if ONNX_MODEL.exists() and META_FILE.exists():
            try:
                self._model = _CrimeNetONNX(ONNX_MODEL, META_FILE)
            except Exception as exc:
                log.error("Error cargando CrimeNet ONNX: %s. Usando reglas.", exc)
        else:
            log.info(
                "CrimeNet ONNX no encontrado en %s. Usando clasificador rule-based. "
                "Ejecuta el training pipeline para generar el modelo.",
                ONNX_MODEL,
            )

    @property
    def mode(self) -> str:
        return "onnx" if self._model else "rules"

    def classify(self, detections: list[dict]) -> ClassificationResult | None:
        """
        Clasifica el frame actual. Mantiene ventana temporal internamente.

        Args:
            detections: lista de detecciones del frame actual (output de ObjectDetector)
        Returns:
            ClassificationResult o None si no se detecta actividad criminal
        """
        if self._model is not None:
            self._model.push(detections)
            return self._model.predict()

        return self._classify_rules(detections)

    # ── Rule-based fallback ──────────────────────────────────────────────────

    @staticmethod
    def _classify_rules(detections: list[dict]) -> ClassificationResult | None:
        if not detections:
            return None

        classes      = {d["class_name"] for d in detections}
        persons      = [d for d in detections if d["class_name"] == "person"]
        person_count = len(persons)
        avg_conf     = sum(d["confidence"] for d in detections) / len(detections)

        weapons = _WEAPON_CLASSES & classes
        if weapons and person_count >= 1:
            return ClassificationResult(
                crime_type   = CrimeType.ARMED_THREAT,
                confidence   = min(avg_conf + 0.1, 0.99),
                matched_rule = f"rule:weapon+person ({weapons})",
            )

        bags = _BAG_CLASSES & classes
        if bags and person_count >= 2:
            if max(d["confidence"] for d in detections) > 0.7:
                return ClassificationResult(
                    crime_type   = CrimeType.ROBBERY,
                    confidence   = avg_conf,
                    matched_rule = "rule:multiple_persons+bag",
                )

        if person_count >= 3 and _cluster_score(persons) > 0.3:
            return ClassificationResult(
                crime_type   = CrimeType.ASSAULT,
                confidence   = avg_conf * 0.9,
                matched_rule = "rule:person_cluster>=3",
            )

        if person_count == 1 and avg_conf > 0.75:
            return ClassificationResult(
                crime_type   = CrimeType.INTRUSION,
                confidence   = avg_conf * 0.8,
                matched_rule = "rule:lone_person_high_conf",
            )

        if person_count >= 1 and avg_conf > 0.55:
            return ClassificationResult(
                crime_type   = CrimeType.SUSPICIOUS,
                confidence   = avg_conf * 0.7,
                matched_rule = "rule:person_detected",
            )

        return None
