"""
Person detector — YOLO11n, first stage of the anomaly pipeline.

Crops the highest-confidence person detection out of each frame before
it is handed to the feature extractor.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

COCO_PERSON_CLASS = 0


@dataclass
class Detection:
    bbox: tuple[int, int, int, int]  # x1, y1, x2, y2
    confidence: float
    crop: np.ndarray  # BGR crop of the frame


class PersonDetector:

    def __init__(
        self,
        model_path: str | Path = "yolo11n.pt",
        confidence: float = 0.5,
        device: str = "cpu",
    ):
        self.model_path = str(model_path)
        self.confidence = confidence
        self.device = device
        self.model = None
        self._ready = False

    def load(self) -> bool:
        try:
            from ultralytics import YOLO

            self.model = YOLO(self.model_path)
            self.model.to(self.device)
            self._ready = True
            return True
        except Exception:
            self._ready = False
            return False

    @property
    def ready(self) -> bool:
        return self._ready

    def detect(self, frame_bgr: np.ndarray) -> list[Detection]:
        if not self._ready:
            return []

        results = self.model(frame_bgr, conf=self.confidence, verbose=False)
        detections = []

        for result in results:
            if result.boxes is None:
                continue
            for box in result.boxes:
                if int(box.cls[0]) != COCO_PERSON_CLASS:
                    continue

                x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                h, w = frame_bgr.shape[:2]
                x1, y1 = max(0, x1), max(0, y1)
                x2, y2 = min(w, x2), min(h, y2)

                if x2 - x1 < 10 or y2 - y1 < 10:
                    continue

                detections.append(Detection(
                    bbox=(x1, y1, x2, y2),
                    confidence=float(box.conf[0]),
                    crop=frame_bgr[y1:y2, x1:x2].copy(),
                ))

        return detections
