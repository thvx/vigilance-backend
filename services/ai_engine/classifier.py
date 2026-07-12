"""
Anomaly classifier — orchestrates the full production pipeline:

    frame -> YOLO11n (person detector) -> MobileNetV2 (embedding)
          -> circular buffer (32 embeddings, per camera) -> LSTM -> result

Replaces the previous ONNX per-frame classifier and the (unused) VideoMAE
secondary validator. One buffer is kept per camera_id since classification
is temporal, not per-frame.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from pathlib import Path
from typing import Optional

import numpy as np
import torch

from .circular_buffer import CircularFeatureBuffer
from .detector import PersonDetector
from .feature_extractor import MobileNetV2Extractor
from .lstm_model import LSTM_CLASSES, LSTMClassifier, LSTMModelConfig
from .schemas import LSTM_TO_CRIME, ClassificationResult

log = logging.getLogger("ai.classifier")


class AnomalyClassifier:
    """YOLO -> MobileNetV2 -> circular buffer -> LSTM."""

    def __init__(
        self,
        model_path: str | Path,
        yolo_model_path: str | Path = "yolo11n.pt",
        device: str = "cpu",
        detector_confidence: float = 0.5,
        buffer_size: int = 32,
        feature_dim: int = 2048,
        alert_threshold: float = 0.70,
    ):
        self.model_path = Path(model_path)
        self.device = device
        self.buffer_size = buffer_size
        self.feature_dim = feature_dim
        self.alert_threshold = alert_threshold

        self.detector = PersonDetector(
            model_path=yolo_model_path,
            confidence=detector_confidence,
            device=device,
        )
        self.extractor: MobileNetV2Extractor | None = None
        self.classifier: LSTMClassifier | None = None
        self._buffers: dict[str, CircularFeatureBuffer] = {}

        self._ready = False
        self._inference_times: deque[float] = deque(maxlen=500)
        self._total_predictions = 0
        self._total_anomalies = 0

    def load(self) -> bool:
        if not self.model_path.exists():
            log.error("Modelo LSTM no encontrado: %s", self.model_path)
            return False

        try:
            ckpt = torch.load(self.model_path, map_location=self.device, weights_only=False)

            self.classifier = LSTMClassifier(LSTMModelConfig()).to(self.device)
            self.classifier.load_state_dict(ckpt["model_state_dict"])
            self.classifier.eval()

            self.extractor = MobileNetV2Extractor(output_dim=self.feature_dim).to(self.device)
            self.extractor.eval()

            if not self.detector.load():
                log.error("YOLO detector no disponible")
                return False

            self._warmup()

            self._ready = True
            log.info(
                "Pipeline de anomalias listo (YOLO -> MobileNetV2 -> LSTM), modelo: %s",
                self.model_path,
            )
            return True
        except Exception as e:
            log.error("Error cargando pipeline de anomalias: %s", e)
            return False

    def _warmup(self) -> None:
        """JIT-warms the MobileNetV2 + LSTM graphs with dummy tensors (bypasses YOLO)."""
        dummy_crop = np.zeros((224, 224, 3), dtype=np.uint8)
        embedding = self.extractor.extract_from_frame(dummy_crop)

        sequence = embedding.unsqueeze(0).unsqueeze(0).expand(1, self.buffer_size, -1).to(self.device)
        with torch.no_grad():
            self.classifier(sequence)

    @property
    def ready(self) -> bool:
        return self._ready

    def _buffer_for(self, camera_id: str) -> CircularFeatureBuffer:
        buf = self._buffers.get(camera_id)
        if buf is None:
            buf = CircularFeatureBuffer(size=self.buffer_size, feature_dim=self.feature_dim)
            self._buffers[camera_id] = buf
        return buf

    def classify_frame(self, camera_id: str, frame: np.ndarray) -> Optional[ClassificationResult]:
        if not self._ready:
            return None

        t0 = time.monotonic()

        detections = self.detector.detect(frame)
        if not detections:
            return None

        best = max(detections, key=lambda d: d.confidence)
        embedding = self.extractor.extract_from_frame(best.crop)

        buffer = self._buffer_for(camera_id)
        buffer.push(embedding)

        if not buffer.is_ready():
            return None

        sequence = buffer.get_sequence().to(self.device)
        with torch.no_grad():
            logits = self.classifier(sequence)
            probs = torch.softmax(logits, dim=-1).squeeze(0)

        max_prob, pred_idx = probs.max(dim=0)
        pred_idx = int(pred_idx)
        confidence = float(max_prob)

        elapsed_ms = (time.monotonic() - t0) * 1000
        self._inference_times.append(elapsed_ms)
        self._total_predictions += 1

        if confidence < self.alert_threshold:
            return None

        class_name = LSTM_CLASSES[pred_idx]
        crime_type = LSTM_TO_CRIME.get(class_name)
        if crime_type is None:
            return None

        self._total_anomalies += 1
        return ClassificationResult(
            crime_type=crime_type,
            confidence=confidence,
            raw_label=class_name,
            model_used="lstm",
        )

    def get_stats(self) -> dict:
        times = list(self._inference_times)
        avg_ms = sum(times) / len(times) if times else 0
        p95_ms = sorted(times)[int(len(times) * 0.95)] if len(times) > 10 else avg_ms

        return {
            "model_path": str(self.model_path),
            "ready": self._ready,
            "device": self.device,
            "buffer_size": self.buffer_size,
            "cameras_buffered": len(self._buffers),
            "total_predictions": self._total_predictions,
            "total_anomalies": self._total_anomalies,
            "avg_inference_ms": round(avg_ms, 2),
            "p95_inference_ms": round(p95_ms, 2),
        }
