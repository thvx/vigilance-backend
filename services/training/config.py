"""
services/training/config.py
────────────────────────────
Hyperparameters centralizados. Todos los valores sobreescribibles via env vars
para que el pipeline MLOps funcione desde CI/CD sin tocar código.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TrainingConfig:
    # ── Paths ──────────────────────────────────────────────────────
    data_dir:    Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR",    "data/raw")))
    feature_dir: Path = field(default_factory=lambda: Path(os.getenv("FEATURE_DIR", "data/features")))
    model_dir:   Path = field(default_factory=lambda: Path(os.getenv("MODEL_DIR",   "data/models")))
    mlflow_uri:  str  = field(default_factory=lambda: os.getenv("MLFLOW_URI", "http://localhost:5000"))

    # ── Dataset ────────────────────────────────────────────────────
    # Datasets soportados: ucf_crime | rwf2000 | mixed
    dataset:         str   = field(default_factory=lambda: os.getenv("DATASET", "ucf_crime"))
    val_split:       float = field(default_factory=lambda: float(os.getenv("VAL_SPLIT",  "0.15")))
    test_split:      float = field(default_factory=lambda: float(os.getenv("TEST_SPLIT", "0.10")))
    max_clips:       int   = field(default_factory=lambda: int(os.getenv("MAX_CLIPS",    "0")))  # 0 = todos

    # ── Temporal window ────────────────────────────────────────────
    # 2 segundos @ 5 FPS = 10 frames — requisito máximo de latencia de inferencia
    fps:        int = field(default_factory=lambda: int(os.getenv("FPS",        "5")))
    window_sec: int = field(default_factory=lambda: int(os.getenv("WINDOW_SEC", "2")))

    @property
    def n_frames(self) -> int:
        return self.fps * self.window_sec   # 10 frames por ventana

    # ── Feature vector ─────────────────────────────────────────────
    # Features por frame: ver features.py → FrameFeatures
    n_frame_features: int = 8

    @property
    def input_size(self) -> int:
        return self.n_frames * self.n_frame_features   # 10 × 8 = 80

    # ── Model ──────────────────────────────────────────────────────
    hidden_size:  int   = field(default_factory=lambda: int(os.getenv("HIDDEN_SIZE",  "128")))
    lstm_layers:  int   = field(default_factory=lambda: int(os.getenv("LSTM_LAYERS",  "2")))
    dropout:      float = field(default_factory=lambda: float(os.getenv("DROPOUT",    "0.3")))

    # ── Training ───────────────────────────────────────────────────
    epochs:     int   = field(default_factory=lambda: int(os.getenv("EPOCHS",     "40")))
    batch_size: int   = field(default_factory=lambda: int(os.getenv("BATCH_SIZE", "64")))
    lr:         float = field(default_factory=lambda: float(os.getenv("LR",       "1e-3")))
    weight_decay: float = field(default_factory=lambda: float(os.getenv("WEIGHT_DECAY", "1e-4")))
    patience:   int   = field(default_factory=lambda: int(os.getenv("PATIENCE",   "8")))   # early stop

    # ── YOLO (para extracción de features) ─────────────────────────
    yolo_model:         str   = field(default_factory=lambda: os.getenv("YOLO_MODEL", "yolov8n.pt"))
    yolo_confidence:    float = field(default_factory=lambda: float(os.getenv("YOLO_CONFIDENCE", "0.4")))
    yolo_device:        str   = field(default_factory=lambda: os.getenv("DEVICE", "cpu"))

    # ── Gemini (auto-labeling de clips sin etiquetar) ──────────────
    gemini_api_key:     str   = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    gemini_model:       str   = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-1.5-flash"))
    gemini_batch_size:  int   = field(default_factory=lambda: int(os.getenv("GEMINI_BATCH", "8")))

    # ── ONNX export ────────────────────────────────────────────────
    onnx_opset:  int  = field(default_factory=lambda: int(os.getenv("ONNX_OPSET",  "17")))
    onnx_name:   str  = field(default_factory=lambda: os.getenv("ONNX_NAME", "crimenet.onnx"))

    # ── Crime labels ───────────────────────────────────────────────
    # Orden fijo → índice de clase es la posición en esta lista
    crime_labels: list[str] = field(default_factory=lambda: [
        "armed_threat",   # 0 — critical
        "robbery",        # 1 — high
        "assault",        # 2 — high
        "vandalism",      # 3 — medium
        "intrusion",      # 4 — medium
        "suspicious",     # 5 — low
    ])

    @property
    def n_classes(self) -> int:
        return len(self.crime_labels)

    # ── UCF-Crime label mapping ────────────────────────────────────
    ucf_to_crime: dict[str, str] = field(default_factory=lambda: {
        "Shooting":        "armed_threat",
        "Explosion":       "armed_threat",
        "Robbery":         "robbery",
        "Shoplifting":     "robbery",
        "Stealing":        "robbery",
        "Burglary":        "intrusion",
        "Arrest":          "intrusion",
        "Assault":         "assault",
        "Abuse":           "assault",
        "Fighting":        "assault",
        "Vandalism":       "vandalism",
        "Arson":           "vandalism",
        "RoadAccidents":   "suspicious",
        "Normal_Videos":   None,    # descartados del training
    })

    # ── RWF-2000 label mapping ─────────────────────────────────────
    rwf_to_crime: dict[str, str] = field(default_factory=lambda: {
        "Fight":    "assault",
        "NonFight": None,   # descartados
    })


# Singleton para uso por defecto en todos los módulos
CFG = TrainingConfig()
