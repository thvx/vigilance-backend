"""
services/training/dataset.py
──────────────────────────────
Data pipeline para entrenamiento de CrimeNet.

Flujo:
  1. Carga clips de UCF-Crime o RWF-2000 desde disco.
  2. Extrae N frames por clip usando OpenCV.
  3. Corre YOLOv8n sobre cada frame → detecciones.
  4. Convierte detecciones → FrameFeatures → vector numpy.
  5. Guarda features + etiqueta en disco (cache) para no re-procesar.

El cache en disco (features/*.npy) hace que el training sea O(1) en re-runs.
"""
from __future__ import annotations

import json
import logging
import pickle
from pathlib import Path
from typing import Iterator

import cv2
import numpy as np
import torch
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler

from config import CFG, TrainingConfig
from features import TemporalWindow, extract_frame_features

log = logging.getLogger("dataset")


# ── UCF-Crime directory structure ──────────────────────────────────────────────
# data/raw/UCF_Crime/
#   Anomaly_Videos/
#     Abuse/Abuse001_x264.mp4 ...
#     Arrest/...
#     Normal_Videos/...
#   Anomaly_Detection_splits/
#     Anomaly_Train.txt
#     Anomaly_Test.txt

# ── RWF-2000 directory structure ───────────────────────────────────────────────
# data/raw/RWF-2000/
#   train/
#     Fight/...mp4
#     NonFight/...mp4
#   val/
#     Fight/...mp4
#     NonFight/...mp4


def _sample_frames(video_path: Path, n_frames: int) -> list[np.ndarray]:
    """
    Extrae n_frames frames distribuidos uniformemente del video.
    Retorna lista de arrays BGR (H, W, 3).
    """
    cap = cv2.VideoCapture(str(video_path))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total <= 0:
        cap.release()
        return []

    indices = np.linspace(0, total - 1, n_frames, dtype=int)
    frames  = []
    for idx in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
        ok, frame = cap.read()
        if ok:
            frames.append(frame)
    cap.release()
    return frames


def _run_yolo(frames: list[np.ndarray], yolo, cfg: TrainingConfig) -> list[list[dict]]:
    """Corre YOLO en una lista de frames, retorna lista de listas de detecciones."""
    RELEVANT = {0: "person", 1: "bicycle", 2: "car", 16: "dog",
                24: "backpack", 26: "handbag", 28: "suitcase",
                43: "knife", 76: "scissors"}
    all_dets = []
    for frame in frames:
        h, w = frame.shape[:2]
        results = yolo.predict(frame, conf=cfg.yolo_confidence, verbose=False)
        dets = []
        for r in results:
            for box in r.boxes:
                cls_id = int(box.cls[0])
                if cls_id not in RELEVANT:
                    continue
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                dets.append({
                    "class_name": RELEVANT[cls_id],
                    "confidence": float(box.conf[0]),
                    "bbox": [x1/w, y1/h, x2/w, y2/h],
                })
        all_dets.append(dets)
    return all_dets


def extract_clip_features(
    video_path: Path,
    yolo,
    cfg: TrainingConfig,
) -> np.ndarray:
    """
    Procesa un clip completo → array (n_frames, n_frame_features).
    """
    frames = _sample_frames(video_path, cfg.n_frames)
    if not frames:
        return np.zeros((cfg.n_frames, cfg.n_frame_features), dtype=np.float32)

    all_dets = _run_yolo(frames, yolo, cfg)

    window   = TemporalWindow(cfg.n_frames)
    for dets in all_dets:
        window.push(extract_frame_features(dets))

    return window.to_numpy()   # (n_frames, n_frame_features)


def _load_yolo(cfg: TrainingConfig):
    """Carga YOLOv8n para extracción de features."""
    from ultralytics import YOLO
    model = YOLO(cfg.yolo_model)
    model.to(cfg.yolo_device)
    return model


# ── Clip scanners ──────────────────────────────────────────────────────────────

def _scan_ucf_crime(root: Path, cfg: TrainingConfig) -> list[tuple[Path, str]]:
    """Escanea UCF-Crime y retorna lista de (video_path, crime_label)."""
    anomaly_dir = root / "Anomaly_Videos"
    if not anomaly_dir.exists():
        log.warning("UCF-Crime no encontrado en %s", anomaly_dir)
        return []

    clips = []
    for category_dir in sorted(anomaly_dir.iterdir()):
        if not category_dir.is_dir():
            continue
        label = cfg.ucf_to_crime.get(category_dir.name)
        if label is None:
            continue   # Normal_Videos y categorías sin mapeo se saltan
        for video in sorted(category_dir.glob("*.mp4")):
            clips.append((video, label))
        for video in sorted(category_dir.glob("*.avi")):
            clips.append((video, label))

    log.info("UCF-Crime: %d clips encontrados", len(clips))
    return clips


def _scan_rwf2000(root: Path, cfg: TrainingConfig) -> list[tuple[Path, str]]:
    """Escanea RWF-2000 (train + val) y retorna lista de (video_path, crime_label)."""
    clips = []
    for split in ("train", "val"):
        split_dir = root / split
        if not split_dir.exists():
            continue
        for class_dir in sorted(split_dir.iterdir()):
            label = cfg.rwf_to_crime.get(class_dir.name)
            if label is None:
                continue
            for video in sorted(class_dir.glob("*.avi")):
                clips.append((video, label))
            for video in sorted(class_dir.glob("*.mp4")):
                clips.append((video, label))

    log.info("RWF-2000: %d clips encontrados", len(clips))
    return clips


# ── Feature extraction pipeline ───────────────────────────────────────────────

def build_feature_cache(cfg: TrainingConfig, force: bool = False) -> Path:
    """
    Procesa todos los clips y guarda features en disco.
    Retorna la ruta del archivo cache.

    Cache format: pickle de lista de dict:
      [{"features": np.ndarray (n_frames, n_feat), "label": int, "path": str}, ...]
    """
    cache_path = cfg.feature_dir / f"features_{cfg.dataset}_w{cfg.window_sec}s.pkl"
    cfg.feature_dir.mkdir(parents=True, exist_ok=True)

    if cache_path.exists() and not force:
        log.info("Cache encontrado: %s (usar --force para re-extraer)", cache_path)
        return cache_path

    log.info("Construyendo feature cache para dataset='%s'...", cfg.dataset)
    yolo = _load_yolo(cfg)

    if cfg.dataset == "ucf_crime":
        clips = _scan_ucf_crime(cfg.data_dir / "UCF_Crime", cfg)
    elif cfg.dataset == "rwf2000":
        clips = _scan_rwf2000(cfg.data_dir / "RWF-2000", cfg)
    elif cfg.dataset == "mixed":
        clips  = _scan_ucf_crime(cfg.data_dir / "UCF_Crime", cfg)
        clips += _scan_rwf2000(cfg.data_dir / "RWF-2000", cfg)
    else:
        raise ValueError(f"Dataset desconocido: {cfg.dataset}")

    if cfg.max_clips > 0:
        clips = clips[:cfg.max_clips]

    label_to_idx = {lbl: i for i, lbl in enumerate(cfg.crime_labels)}
    records      = []

    for i, (video_path, label_str) in enumerate(clips):
        if i % 50 == 0:
            log.info("  Procesando clip %d/%d...", i, len(clips))
        try:
            features = extract_clip_features(video_path, yolo, cfg)
            records.append({
                "features": features,
                "label":    label_to_idx[label_str],
                "path":     str(video_path),
            })
        except Exception as exc:
            log.warning("  Error en %s: %s", video_path.name, exc)

    with open(cache_path, "wb") as f:
        pickle.dump(records, f)

    log.info("Cache guardado: %s (%d clips)", cache_path, len(records))
    return cache_path


# ── PyTorch Dataset ────────────────────────────────────────────────────────────

class CrimeDataset(Dataset):
    """Dataset PyTorch que carga features desde el cache en disco."""

    def __init__(self, records: list[dict]) -> None:
        self.records = records

    def __len__(self) -> int:
        return len(self.records)

    def __getitem__(self, idx: int) -> tuple[torch.Tensor, torch.Tensor]:
        r = self.records[idx]
        x = torch.from_numpy(r["features"]).float()   # (n_frames, n_features)
        y = torch.tensor(r["label"], dtype=torch.long)
        return x, y


def make_dataloaders(
    cache_path: Path,
    cfg: TrainingConfig,
) -> tuple[DataLoader, DataLoader, DataLoader]:
    """
    Carga cache, hace split train/val/test y retorna DataLoaders.
    Usa WeightedRandomSampler para balancear clases desbalanceadas.
    """
    with open(cache_path, "rb") as f:
        records = pickle.load(f)

    rng    = np.random.default_rng(42)
    rng.shuffle(records)

    n      = len(records)
    n_test = int(n * cfg.test_split)
    n_val  = int(n * cfg.val_split)

    test_rec  = records[:n_test]
    val_rec   = records[n_test:n_test + n_val]
    train_rec = records[n_test + n_val:]

    log.info("Split — train: %d  val: %d  test: %d", len(train_rec), len(val_rec), len(test_rec))

    # Weighted sampler para clases desbalanceadas
    train_labels = [r["label"] for r in train_rec]
    class_counts = np.bincount(train_labels, minlength=cfg.n_classes).astype(float)
    class_counts = np.where(class_counts == 0, 1, class_counts)
    weights      = 1.0 / class_counts
    sample_weights = torch.tensor([weights[l] for l in train_labels])
    sampler = WeightedRandomSampler(sample_weights, len(train_rec), replacement=True)

    train_dl = DataLoader(CrimeDataset(train_rec), batch_size=cfg.batch_size,
                          sampler=sampler, num_workers=2, pin_memory=True)
    val_dl   = DataLoader(CrimeDataset(val_rec),   batch_size=cfg.batch_size,
                          shuffle=False, num_workers=2)
    test_dl  = DataLoader(CrimeDataset(test_rec),  batch_size=cfg.batch_size,
                          shuffle=False, num_workers=2)

    return train_dl, val_dl, test_dl
