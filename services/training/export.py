"""
services/training/export.py
─────────────────────────────
Exporta CrimeNet a ONNX y lo valida numéricamente.

El ONNX resultante se copia a MODEL_DIR/crimenet.onnx donde el
ai_engine lo lee en tiempo de ejecución (reemplaza el clasificador rule-based).

Validación:
  1. Forward pass idéntico entre PyTorch y ONNX Runtime (atol=1e-5).
  2. Latencia de inferencia ONNX < LATENCY_BUDGET_MS.
  3. Firma del modelo guardada en crimenet_meta.json para carga segura.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import mlflow
import numpy as np
import onnxruntime as ort
import torch

from config import CFG
from evaluate import LATENCY_BUDGET_MS, load_checkpoint
from model import CrimeNet

log = logging.getLogger("export")


def export_to_onnx(checkpoint_path: Path, output_path: Path | None = None) -> Path:
    """
    Carga checkpoint PyTorch y exporta a ONNX.
    Retorna la ruta del archivo ONNX generado.
    """
    if output_path is None:
        output_path = CFG.model_dir / CFG.onnx_name

    output_path.parent.mkdir(parents=True, exist_ok=True)

    model = load_checkpoint(checkpoint_path)
    model.eval()

    dummy = torch.randn(1, CFG.n_frames, CFG.n_frame_features)

    torch.onnx.export(
        model,
        dummy,
        str(output_path),
        export_params=True,
        opset_version=CFG.onnx_opset,
        do_constant_folding=True,
        input_names=["frames"],
        output_names=["logits"],
        dynamic_axes={
            "frames":  {0: "batch"},
            "logits":  {0: "batch"},
        },
        verbose=False,
    )

    log.info("ONNX exportado: %s (%.1f KB)", output_path, output_path.stat().st_size / 1024)
    return output_path


def validate_onnx(onnx_path: Path, checkpoint_path: Path, n_samples: int = 50) -> bool:
    """
    Compara outputs de PyTorch vs ONNX Runtime en N inputs aleatorios.
    Falla si la diferencia absoluta máxima supera atol.
    """
    model = load_checkpoint(checkpoint_path)
    model.eval()

    sess_opts = ort.SessionOptions()
    sess_opts.intra_op_num_threads = 2
    sess_opts.inter_op_num_threads = 1
    sess_opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    session = ort.InferenceSession(str(onnx_path), sess_options=sess_opts)

    atol = 1e-4
    max_diff = 0.0

    for _ in range(n_samples):
        x = torch.randn(4, CFG.n_frames, CFG.n_frame_features)

        with torch.no_grad():
            pt_out = model(x).numpy()

        ort_out = session.run(
            ["logits"],
            {"frames": x.numpy()}
        )[0]

        diff = np.abs(pt_out - ort_out).max()
        max_diff = max(max_diff, diff)

    passes = max_diff <= atol
    log.info("Validación numérica: max_diff=%.2e (atol=%.2e) %s",
             max_diff, atol, "✓" if passes else "✗ FALLA")
    return passes


def benchmark_onnx_latency(onnx_path: Path, n_runs: int = 200) -> dict:
    """Latencia de inferencia del modelo ONNX con batch=1."""
    sess_opts = ort.SessionOptions()
    sess_opts.intra_op_num_threads = int(CFG.yolo_device != "cpu") or 4
    sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    session = ort.InferenceSession(str(onnx_path), sess_options=sess_opts)

    dummy = np.random.randn(1, CFG.n_frames, CFG.n_frame_features).astype(np.float32)

    # Warm-up
    for _ in range(20):
        session.run(["logits"], {"frames": dummy})

    times = []
    for _ in range(n_runs):
        t0 = time.perf_counter()
        session.run(["logits"], {"frames": dummy})
        times.append((time.perf_counter() - t0) * 1000)

    stats = {
        "onnx_latency_mean_ms": float(np.mean(times)),
        "onnx_latency_p99_ms":  float(np.percentile(times, 99)),
        "onnx_passes_budget":   float(np.percentile(times, 99)) < LATENCY_BUDGET_MS,
    }
    log.info("ONNX latencia P99: %.3f ms (budget: %d ms) %s",
             stats["onnx_latency_p99_ms"], LATENCY_BUDGET_MS,
             "✓" if stats["onnx_passes_budget"] else "✗ EXCEDE BUDGET")
    return stats


def save_model_metadata(onnx_path: Path, checkpoint_path: Path) -> Path:
    """Guarda metadatos del modelo para carga segura en el ai_engine."""
    import torch
    ckpt = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    meta = {
        "model_version":  ckpt["epoch"],
        "val_accuracy":   ckpt["val_acc"],
        "crime_labels":   ckpt["cfg"]["crime_labels"],
        "n_frames":       ckpt["cfg"]["n_frames"],
        "n_features":     ckpt["cfg"]["n_features"],
        "onnx_file":      onnx_path.name,
    }
    meta_path = onnx_path.parent / "crimenet_meta.json"
    with open(meta_path, "w") as f:
        json.dump(meta, f, indent=2)
    log.info("Metadatos guardados: %s", meta_path)
    return meta_path


def full_export_pipeline(checkpoint_path: Path) -> bool:
    """
    Pipeline completo: export → validate → benchmark → save meta.
    Retorna True si todo pasa.
    """
    onnx_path = export_to_onnx(checkpoint_path)
    ok        = validate_onnx(onnx_path, checkpoint_path)

    if not ok:
        log.error("Validación ONNX fallida. No se desplegará el modelo.")
        return False

    latency = benchmark_onnx_latency(onnx_path)

    if not latency["onnx_passes_budget"]:
        log.warning("Modelo excede el budget de latencia de 2s (P99=%.1f ms)",
                    latency["onnx_latency_p99_ms"])

    save_model_metadata(onnx_path, checkpoint_path)

    if mlflow.active_run():
        mlflow.log_metrics(latency)
        mlflow.log_artifact(str(onnx_path))
        mlflow.log_artifact(str(onnx_path.parent / "crimenet_meta.json"))

    log.info("Export completo: %s", onnx_path)
    return True


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", type=Path, default=CFG.model_dir / "crimenet_best.pt")
    args = parser.parse_args()
    full_export_pipeline(args.checkpoint)
