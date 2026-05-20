"""
VideoMAE-based crime activity classifier.
Wraps OPear/videomae-large-finetuned-UCF-Crime (HuggingFace Hub).
Input: 16 BGR frames (numpy arrays) → classification result dict.
"""
from __future__ import annotations

import logging

import cv2
import numpy as np
import torch
from PIL import Image
from transformers import VideoMAEForVideoClassification, VideoMAEImageProcessor

from config import (
    BUFFER_SIZE,
    CONFIDENCE_CRITICAL,
    CONFIDENCE_SUSPICIOUS,
    DEVICE,
    DISPLAY_TOPK,
    MODEL_NAME,
    NORMAL_LABEL,
)

log = logging.getLogger("videomae_classifier")


def _resolve_device() -> str:
    if DEVICE != "auto":
        return DEVICE
    if torch.cuda.is_available():
        return "cuda"
    if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


class VideoMAEClassifier:
    def __init__(self) -> None:
        log.info("Cargando modelo VideoMAE: %s", MODEL_NAME)
        self.processor = VideoMAEImageProcessor.from_pretrained(MODEL_NAME)
        self.model = VideoMAEForVideoClassification.from_pretrained(
            MODEL_NAME, ignore_mismatched_sizes=True
        )
        self.model.eval()

        self._device = _resolve_device()
        self.model = self.model.to(self._device)
        log.info("VideoMAE listo en %s", self._device)

    def classify_frames(self, frames: list[np.ndarray]) -> dict:
        from datetime import datetime, timezone

        selected = list(frames[:BUFFER_SIZE])

        # Pad with last frame if buffer is short (shouldn't happen in normal flow)
        if len(selected) < BUFFER_SIZE:
            selected += [selected[-1]] * (BUFFER_SIZE - len(selected))

        # BGR → RGB → PIL
        pil_frames = [
            Image.fromarray(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
            for f in selected
        ]

        inputs = self.processor(images=pil_frames, return_tensors="pt")
        inputs = {k: v.to(self._device) for k, v in inputs.items()}

        with torch.no_grad():
            outputs = self.model(**inputs)

        probs = torch.softmax(outputs.logits, dim=1)[0]

        top_k = torch.topk(probs, k=min(DISPLAY_TOPK, len(probs)))
        top3 = [
            {
                "label": self.model.config.id2label[idx.item()],
                "label_id": idx.item(),
                "confidence": round(val.item(), 4),
            }
            for val, idx in zip(top_k.values, top_k.indices)
        ]

        best_idx = int(probs.argmax())
        best_label: str = self.model.config.id2label[best_idx]
        best_conf = float(probs[best_idx])

        if best_label == NORMAL_LABEL or best_conf < CONFIDENCE_SUSPICIOUS:
            alert_level = "NORMAL"
            alert_color = "green"
        elif best_conf >= CONFIDENCE_CRITICAL:
            alert_level = "CRÍTICA"
            alert_color = "red"
        else:
            alert_level = "SOSPECHOSA"
            alert_color = "yellow"

        return {
            "label": best_label,
            "label_id": best_idx,
            "confidence": round(best_conf, 4),
            "alert_level": alert_level,
            "alert_color": alert_color,
            "top3": top3,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "device": self._device,
            "frames_analyzed": len(selected),
        }
