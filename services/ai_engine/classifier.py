"""
Video classifiers — ONNX primary (per-frame, ~5ms), VideoMAE secondary (batch).

ONNX runs the UCF-Crime trained MobileNetV3Small model for real-time
per-frame classification at 5+ fps on CPU.

VideoMAE is optional and only used for temporal validation when available.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from .schemas import (
    KINETICS_CRIME_MAP,
    UCF_CLASSES,
    UCF_TO_CRIME,
    ClassificationResult,
    CrimeType,
)

log = logging.getLogger("ai.classifier")

ONNX_SIZE = 64
ONNX_CONFIDENCE_THRESHOLD = 0.55
VIDEOMAE_FRAMES = 16
VIDEOMAE_SIZE = 224


class ONNXClassifier:
    """Per-frame UCF-Crime classifier — primary engine for real-time."""

    def __init__(self, model_path: str | Path | None = None):
        self.model_path = Path(model_path) if model_path else Path("data/models/crime_classifier.onnx")
        self._session = None
        self._input_name: str | None = None
        self._ready = False
        self._inference_times: deque[float] = deque(maxlen=500)
        self._total_predictions = 0
        self._total_anomalies = 0

    def load(self) -> bool:
        if not self.model_path.exists():
            log.error("ONNX model no encontrado: %s", self.model_path)
            return False
        try:
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            opts.intra_op_num_threads = 2
            opts.inter_op_num_threads = 1
            opts.enable_mem_pattern = True

            self._session = ort.InferenceSession(
                str(self.model_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            self._input_name = self._session.get_inputs()[0].name

            inp = self._session.get_inputs()[0]
            out = self._session.get_outputs()[0]
            log.info(
                "ONNX listo: input=%s %s → output=%s %s",
                inp.name, inp.shape, out.name, out.shape,
            )

            self._ready = True
            return True
        except Exception as e:
            log.error("Error cargando ONNX: %s", e)
            return False

    @property
    def ready(self) -> bool:
        return self._ready

    def classify_frame(self, frame: np.ndarray) -> Optional[ClassificationResult]:
        if not self._ready:
            return None

        t0 = time.monotonic()

        img = cv2.resize(frame, (ONNX_SIZE, ONNX_SIZE))
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        img = img.astype(np.float32) * (1.0 / 255.0)
        img = np.expand_dims(img, axis=0)

        preds = self._session.run(None, {self._input_name: img})[0][0]
        class_idx = int(np.argmax(preds))
        confidence = float(preds[class_idx])

        elapsed_ms = (time.monotonic() - t0) * 1000
        self._inference_times.append(elapsed_ms)
        self._total_predictions += 1

        if confidence < ONNX_CONFIDENCE_THRESHOLD:
            return None

        class_name = UCF_CLASSES[class_idx] if class_idx < len(UCF_CLASSES) else "unknown"
        crime_type = UCF_TO_CRIME.get(class_name)
        if crime_type is None:
            return None

        self._total_anomalies += 1
        return ClassificationResult(
            crime_type=crime_type,
            confidence=confidence,
            raw_label=class_name,
            model_used="onnx",
        )

    def get_stats(self) -> dict:
        times = list(self._inference_times)
        avg_ms = sum(times) / len(times) if times else 0
        p95_ms = sorted(times)[int(len(times) * 0.95)] if len(times) > 10 else avg_ms
        max_fps = 1000.0 / avg_ms if avg_ms > 0 else 0

        return {
            "model_path": str(self.model_path),
            "ready": self._ready,
            "total_predictions": self._total_predictions,
            "total_anomalies": self._total_anomalies,
            "avg_inference_ms": round(avg_ms, 2),
            "p95_inference_ms": round(p95_ms, 2),
            "max_theoretical_fps": round(max_fps, 1),
        }


class VideoMAEClassifier:
    """HuggingFace VideoMAE — optional temporal validator."""

    def __init__(self, model_id: str, device: str = "cpu", half_precision: bool = False):
        self.model_id = model_id
        self.device = device
        self.half_precision = half_precision
        self.model = None
        self.processor = None
        self.id2label: dict[int, str] = {}
        self._ready = False
        self._load_time_ms: float = 0
        self._inference_times: deque[float] = deque(maxlen=200)
        self._total_predictions = 0
        self._total_anomalies = 0

    def load(self) -> bool:
        try:
            import torch
            from transformers import AutoImageProcessor, VideoMAEForVideoClassification

            t0 = time.time()
            log.info("Cargando VideoMAE: %s ...", self.model_id)

            self.processor = AutoImageProcessor.from_pretrained(self.model_id)
            self.model = VideoMAEForVideoClassification.from_pretrained(self.model_id)
            self.model.eval()

            if self.device == "cuda" and torch.cuda.is_available():
                self.model = self.model.to("cuda")
                if self.half_precision:
                    self.model = self.model.half()

            self.id2label = self.model.config.id2label
            self._load_time_ms = (time.time() - t0) * 1000
            self._ready = True
            log.info(
                "VideoMAE listo (%d clases, %.0fms carga)",
                len(self.id2label), self._load_time_ms,
            )
            return True
        except Exception as e:
            log.warning("VideoMAE no disponible: %s", e)
            self._ready = False
            return False

    @property
    def ready(self) -> bool:
        return self._ready

    def classify(self, frames: list[np.ndarray]) -> Optional[ClassificationResult]:
        if not self._ready or len(frames) < VIDEOMAE_FRAMES:
            return None

        import torch

        t0 = time.monotonic()
        try:
            rgb_frames = []
            for f in frames[:VIDEOMAE_FRAMES]:
                resized = cv2.resize(f, (VIDEOMAE_SIZE, VIDEOMAE_SIZE))
                rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
                rgb_frames.append(rgb)

            inputs = self.processor(rgb_frames, return_tensors="pt")
            if self.device == "cuda":
                inputs = {k: v.to("cuda") for k, v in inputs.items()}
                if self.half_precision:
                    inputs = {
                        k: v.half() if v.dtype == torch.float32 else v
                        for k, v in inputs.items()
                    }

            with torch.no_grad():
                logits = self.model(**inputs).logits[0]

            probs = torch.softmax(logits, dim=-1)
            top_idx = probs.argmax(-1).item()
            top_conf = probs[top_idx].item()
            top_label = self.id2label.get(top_idx, f"class_{top_idx}")

            elapsed_ms = (time.monotonic() - t0) * 1000
            self._inference_times.append(elapsed_ms)
            self._total_predictions += 1

            crime_type = self._map_to_crime(top_label, probs)
            if crime_type is None:
                return None

            self._total_anomalies += 1
            return ClassificationResult(
                crime_type=crime_type,
                confidence=top_conf,
                raw_label=top_label,
                model_used="videomae",
            )
        except Exception as e:
            log.error("VideoMAE error: %s", e)
            return None

    def _map_to_crime(self, top_label: str, probs) -> Optional[CrimeType]:
        direct = KINETICS_CRIME_MAP.get(top_label)
        if direct is not None:
            return direct

        crime_scores: dict[CrimeType, float] = {}
        for idx, prob in enumerate(probs):
            label = self.id2label.get(idx, "")
            ct = KINETICS_CRIME_MAP.get(label)
            if ct is not None:
                crime_scores[ct] = crime_scores.get(ct, 0) + prob.item()

        if crime_scores:
            best = max(crime_scores, key=lambda k: crime_scores[k])
            if crime_scores[best] >= 0.15:
                return best
        return None

    def get_stats(self) -> dict:
        times = list(self._inference_times)
        avg_ms = sum(times) / len(times) if times else 0
        return {
            "model_id": self.model_id,
            "device": self.device,
            "ready": self._ready,
            "load_time_ms": round(self._load_time_ms, 1),
            "total_predictions": self._total_predictions,
            "total_anomalies": self._total_anomalies,
            "avg_inference_ms": round(avg_ms, 1),
            "num_classes": len(self.id2label),
        }
