from __future__ import annotations
import os

MODEL_NAME           = os.environ.get("MODEL_NAME", "OPear/videomae-large-finetuned-UCF-Crime")
DEVICE               = os.environ.get("DEVICE", "auto")
BUFFER_SIZE          = int(os.environ.get("BUFFER_SIZE", "16"))
CAPTURE_INTERVAL_SEC = int(os.environ.get("CAPTURE_INTERVAL_SEC", "2"))
CONFIDENCE_CRITICAL  = float(os.environ.get("CONFIDENCE_CRITICAL", "0.80"))
CONFIDENCE_SUSPICIOUS= float(os.environ.get("CONFIDENCE_SUSPICIOUS", "0.50"))
DISPLAY_TOPK         = int(os.environ.get("DISPLAY_TOPK", "3"))
PORT                 = int(os.environ.get("AI_ENGINE_PORT", "8001"))

NORMAL_LABEL = "Normal Videos"

LABELS = [
    "Abuse", "Arrest", "Arson", "Assault", "Burglary",
    "Explosion", "Fighting", "Normal Videos", "Road Accidents",
    "Robbery", "Shooting", "Shoplifting", "Stealing", "Vandalism",
]