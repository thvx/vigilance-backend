"""
services/training/evaluate.py
───────────────────────────────
Evaluación del modelo en el test set.

Genera:
  - Accuracy, precision, recall, F1 por clase
  - Confusion matrix (guardada como artefacto MLflow)
  - Benchmark de latencia de inferencia (debe ser < 2000ms para ventana de 10 frames)
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import mlflow
import numpy as np
import torch
import torch.nn.functional as F
from sklearn.metrics import (
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)

from config import CFG
from dataset import make_dataloaders
from model import CrimeNet, build_model

log = logging.getLogger("evaluate")
DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")

LATENCY_BUDGET_MS = 2000   # requisito máximo de latencia


def load_checkpoint(checkpoint_path: Path) -> CrimeNet:
    """Carga el modelo desde checkpoint .pt."""
    ckpt  = torch.load(checkpoint_path, map_location=DEVICE, weights_only=False)
    c     = ckpt["cfg"]
    model = CrimeNet(
        n_features  = c["n_features"],
        n_frames    = c["n_frames"],
        hidden_size = c["hidden_size"],
        lstm_layers = c["lstm_layers"],
        n_classes   = c["n_classes"],
        dropout     = c["dropout"],
    )
    model.load_state_dict(ckpt["model_state"])
    model.to(DEVICE).eval()
    log.info("Checkpoint cargado: epoch=%d val_acc=%.3f", ckpt["epoch"], ckpt["val_acc"])
    return model


def benchmark_latency(model: CrimeNet, n_runs: int = 200) -> dict:
    """
    Mide latencia de inferencia para una sola ventana (batch=1).
    Retorna estadísticas en ms.
    Debe completarse en < LATENCY_BUDGET_MS ms.
    """
    model.eval()
    dummy = torch.randn(1, CFG.n_frames, CFG.n_frame_features).to(DEVICE)

    # Warm-up
    for _ in range(10):
        with torch.no_grad():
            model(dummy)

    times = []
    for _ in range(n_runs):
        t0 = time.perf_counter()
        with torch.no_grad():
            model(dummy)
        times.append((time.perf_counter() - t0) * 1000)

    stats = {
        "latency_mean_ms":   float(np.mean(times)),
        "latency_p50_ms":    float(np.percentile(times, 50)),
        "latency_p95_ms":    float(np.percentile(times, 95)),
        "latency_p99_ms":    float(np.percentile(times, 99)),
        "latency_budget_ms": LATENCY_BUDGET_MS,
        "passes_budget":     float(np.percentile(times, 99)) < LATENCY_BUDGET_MS,
    }
    return stats


@torch.no_grad()
def run_evaluation(
    model: CrimeNet,
    cache_path: Path,
    run_id: str | None = None,
) -> dict:
    """
    Evalúa el modelo en el test set.
    Registra métricas en MLflow si run_id está activo.
    """
    _, _, test_dl = make_dataloaders(cache_path, CFG)

    all_preds, all_labels = [], []
    for x, y in test_dl:
        x = x.to(DEVICE)
        logits = model(x)
        preds  = logits.argmax(1).cpu().numpy()
        all_preds.extend(preds)
        all_labels.extend(y.numpy())

    all_preds  = np.array(all_preds)
    all_labels = np.array(all_labels)
    labels_idx = list(range(CFG.n_classes))

    acc       = (all_preds == all_labels).mean()
    precision = precision_score(all_labels, all_preds, labels=labels_idx, average="macro", zero_division=0)
    recall    = recall_score(all_labels,    all_preds, labels=labels_idx, average="macro", zero_division=0)
    f1        = f1_score(all_labels,        all_preds, labels=labels_idx, average="macro", zero_division=0)
    cm        = confusion_matrix(all_labels, all_preds, labels=labels_idx)

    report = classification_report(
        all_labels, all_preds,
        labels=labels_idx,
        target_names=CFG.crime_labels,
        zero_division=0,
    )

    latency = benchmark_latency(model)

    log.info("=== Evaluación en test set ===")
    log.info("  Accuracy:  %.3f", acc)
    log.info("  Precision: %.3f (macro)", precision)
    log.info("  Recall:    %.3f (macro)", recall)
    log.info("  F1:        %.3f (macro)", f1)
    log.info("  Latencia P99: %.2f ms (budget: %d ms) %s",
             latency["latency_p99_ms"], LATENCY_BUDGET_MS,
             "✓" if latency["passes_budget"] else "✗ EXCEDE BUDGET")
    log.info("\n%s", report)
    log.info("Confusion matrix:\n%s", cm)

    metrics = {
        "test_accuracy":  float(acc),
        "test_precision": float(precision),
        "test_recall":    float(recall),
        "test_f1":        float(f1),
        **latency,
    }

    # Per-class F1
    per_class_f1 = f1_score(all_labels, all_preds, labels=labels_idx, average=None, zero_division=0)
    for i, label in enumerate(CFG.crime_labels):
        metrics[f"f1_{label}"] = float(per_class_f1[i])

    if mlflow.active_run():
        mlflow.log_metrics(metrics)
        # Confusion matrix como JSON
        cm_path = CFG.model_dir / "confusion_matrix.json"
        cm_data = {
            "matrix": cm.tolist(),
            "labels": CFG.crime_labels,
        }
        with open(cm_path, "w") as f:
            json.dump(cm_data, f, indent=2)
        mlflow.log_artifact(str(cm_path))

        # Report como texto
        report_path = CFG.model_dir / "classification_report.txt"
        with open(report_path, "w") as f:
            f.write(report)
        mlflow.log_artifact(str(report_path))

    return metrics


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", type=Path, default=CFG.model_dir / "crimenet_best.pt")
    parser.add_argument("--cache",      type=Path,
                        default=CFG.feature_dir / f"features_{CFG.dataset}_w{CFG.window_sec}s.pkl")
    args = parser.parse_args()

    model = load_checkpoint(args.checkpoint)
    run_evaluation(model, args.cache)
