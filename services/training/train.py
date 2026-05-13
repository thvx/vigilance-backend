"""
services/training/train.py
───────────────────────────
Training loop de CrimeNet con MLflow tracking.

Uso:
  python train.py                           # usa CFG por defecto
  EPOCHS=60 BATCH_SIZE=128 python train.py  # override via env vars
  python train.py --cache data/features/features_ucf_crime_w2s.pkl
"""
from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

import mlflow
import mlflow.pytorch
import numpy as np
import torch
import torch.nn as nn
from torch.optim import AdamW
from torch.optim.lr_scheduler import CosineAnnealingLR

from config import CFG
from dataset import make_dataloaders
from model import build_model, count_parameters

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("train")

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


def _train_epoch(
    model: nn.Module,
    loader,
    optimizer: torch.optim.Optimizer,
    criterion: nn.Module,
) -> tuple[float, float]:
    model.train()
    total_loss, correct, total = 0.0, 0, 0

    for x, y in loader:
        x, y = x.to(DEVICE), y.to(DEVICE)
        optimizer.zero_grad()
        logits = model(x)
        loss   = criterion(logits, y)
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 1.0)  # gradient clipping
        optimizer.step()

        total_loss += loss.item() * len(y)
        correct    += (logits.argmax(1) == y).sum().item()
        total      += len(y)

    return total_loss / total, correct / total


@torch.no_grad()
def _eval_epoch(
    model: nn.Module,
    loader,
    criterion: nn.Module,
) -> tuple[float, float]:
    model.eval()
    total_loss, correct, total = 0.0, 0, 0

    for x, y in loader:
        x, y = x.to(DEVICE), y.to(DEVICE)
        logits = model(x)
        loss   = criterion(logits, y)

        total_loss += loss.item() * len(y)
        correct    += (logits.argmax(1) == y).sum().item()
        total      += len(y)

    return total_loss / total, correct / total


def train(cache_path: Path) -> Path:
    """
    Entrena CrimeNet y retorna la ruta del mejor checkpoint.
    Registra experimento completo en MLflow.
    """
    train_dl, val_dl, _ = make_dataloaders(cache_path, CFG)

    model     = build_model(CFG).to(DEVICE)
    optimizer = AdamW(model.parameters(), lr=CFG.lr, weight_decay=CFG.weight_decay)
    scheduler = CosineAnnealingLR(optimizer, T_max=CFG.epochs, eta_min=CFG.lr / 20)
    criterion = nn.CrossEntropyLoss(label_smoothing=0.1)

    log.info("CrimeNet | parámetros: %d | device: %s", count_parameters(model), DEVICE)

    mlflow.set_tracking_uri(CFG.mlflow_uri)
    mlflow.set_experiment("vigilance-crimenet")

    best_val_acc  = 0.0
    patience_left = CFG.patience
    checkpoint    = CFG.model_dir / "crimenet_best.pt"
    CFG.model_dir.mkdir(parents=True, exist_ok=True)

    with mlflow.start_run(run_name=f"crimenet-{time.strftime('%Y%m%d-%H%M')}"):
        mlflow.log_params({
            "epochs":       CFG.epochs,
            "batch_size":   CFG.batch_size,
            "lr":           CFG.lr,
            "weight_decay": CFG.weight_decay,
            "hidden_size":  CFG.hidden_size,
            "lstm_layers":  CFG.lstm_layers,
            "dropout":      CFG.dropout,
            "n_frames":     CFG.n_frames,
            "n_features":   CFG.n_frame_features,
            "dataset":      CFG.dataset,
            "device":       str(DEVICE),
        })

        for epoch in range(1, CFG.epochs + 1):
            t0 = time.time()

            train_loss, train_acc = _train_epoch(model, train_dl, optimizer, criterion)
            val_loss,   val_acc   = _eval_epoch(model, val_dl, criterion)
            scheduler.step()

            elapsed = time.time() - t0
            log.info(
                "Epoch %3d/%d | train loss=%.4f acc=%.3f | val loss=%.4f acc=%.3f | %.1fs",
                epoch, CFG.epochs, train_loss, train_acc, val_loss, val_acc, elapsed
            )

            mlflow.log_metrics({
                "train_loss": train_loss,
                "train_acc":  train_acc,
                "val_loss":   val_loss,
                "val_acc":    val_acc,
                "lr":         scheduler.get_last_lr()[0],
            }, step=epoch)

            if val_acc > best_val_acc:
                best_val_acc  = val_acc
                patience_left = CFG.patience
                torch.save({
                    "epoch":      epoch,
                    "model_state": model.state_dict(),
                    "val_acc":    val_acc,
                    "cfg": {
                        "n_features":  CFG.n_frame_features,
                        "n_frames":    CFG.n_frames,
                        "hidden_size": CFG.hidden_size,
                        "lstm_layers": CFG.lstm_layers,
                        "n_classes":   CFG.n_classes,
                        "dropout":     CFG.dropout,
                        "crime_labels": CFG.crime_labels,
                    },
                }, checkpoint)
                log.info("  ✓ Mejor modelo guardado (val_acc=%.3f)", val_acc)
            else:
                patience_left -= 1
                if patience_left == 0:
                    log.info("Early stopping en epoch %d", epoch)
                    break

        mlflow.log_metric("best_val_acc", best_val_acc)
        mlflow.log_artifact(str(checkpoint))
        log.info("Training completo. Mejor val_acc: %.3f", best_val_acc)

    return checkpoint


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path,
                        default=CFG.feature_dir / f"features_{CFG.dataset}_w{CFG.window_sec}s.pkl")
    args = parser.parse_args()

    if not args.cache.exists():
        log.error("Cache no encontrado: %s\nEjecuta primero: python pipeline.py extract", args.cache)
        raise SystemExit(1)

    train(args.cache)
