"""
services/ai_engine/detector.py
───────────────────────────────
YOLOv8-based object detector.
Loads the model once and exposes a synchronous detect() method
that runs in a thread pool to keep the asyncio event loop free.
"""
from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

# COCO classes that map to security-relevant detections
RELEVANT_CLASSES = {
    0:  "person",
    1:  "bicycle",
    2:  "car",
    16: "dog",
    24: "backpack",
    26: "handbag",
    28: "suitcase",
    43: "knife",
    76: "scissors",
}


class ObjectDetector:
    """
    Wraps YOLOv8 inference.
    On CPU: uses ONNX Runtime export for faster inference.
    On GPU: uses native PyTorch path.
    """

    def __init__(self, model_path: Path, device: str, confidence: float) -> None:
        self.confidence = confidence
        self.device = device
        self._model = self._load(model_path, device)
        log.info("Detector loaded on %s (confidence=%.2f)", device, confidence)

    def _load(self, model_path: Path, device: str):
        from ultralytics import YOLO

        # Prefer exported ONNX for CPU (2–3× faster than PyTorch on CPU)
        onnx_path = model_path / "yolov8n.onnx"
        pt_path   = model_path / "yolov8n.pt"

        if device == "cpu" and onnx_path.exists():
            log.info("Loading ONNX model: %s", onnx_path)
            model = YOLO(str(onnx_path), task="detect")
        elif pt_path.exists():
            log.info("Loading PyTorch model: %s", pt_path)
            model = YOLO(str(pt_path))
            model.to(device)
        else:
            # Auto-download YOLOv8n on first run
            log.warning("No model found at %s — downloading yolov8n", model_path)
            model = YOLO("yolov8n.pt")
            model.export(format="onnx", dynamic=True, simplify=True)
            pt_path.parent.mkdir(parents=True, exist_ok=True)

        return model

    def detect(self, frame: np.ndarray) -> list[dict]:
        """
        Run inference on a single frame.
        Returns list of {class_name, confidence, bbox: [x1,y1,x2,y2] normalized}.
        """
        results = self._model.predict(
            frame,
            conf=self.confidence,
            verbose=False,
            stream=False,
        )

        detections: list[dict] = []
        h, w = frame.shape[:2]

        for result in results:
            for box in result.boxes:
                cls_id = int(box.cls[0])
                if cls_id not in RELEVANT_CLASSES:
                    continue
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                detections.append({
                    "class_name":  RELEVANT_CLASSES[cls_id],
                    "confidence":  float(box.conf[0]),
                    "bbox": [x1/w, y1/h, x2/w, y2/h],
                })

        return detections
