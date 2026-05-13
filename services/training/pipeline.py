"""
services/training/pipeline.py
───────────────────────────────
MLOps pipeline simplificado: Dev → Staging → Prod.

Stages (idempotentes — cada una puede reanudarse si falla):
  1. extract   — procesa videos → features cache
  2. label     — auto-labeling con Gemini (opcional)
  3. train     — entrena CrimeNet, tracking MLflow
  4. evaluate  — métricas en test set + benchmark latencia
  5. export    — ONNX + validación numérica
  6. deploy    — copia ONNX al volumen del ai_engine (prod)

Uso:
  python pipeline.py                    # pipeline completo
  python pipeline.py extract train      # solo stages específicos
  python pipeline.py --force extract    # re-extrae features aunque existan
  python pipeline.py deploy             # solo deploy (modelo ya exportado)

Dev → Prod:
  - En dev: corre pipeline completo localmente.
  - En CI/CD: docker run training python pipeline.py extract train evaluate export
  - Deploy: pipeline.py deploy copia crimenet.onnx al volumen compartido.
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import time
from pathlib import Path

import mlflow

from config import CFG
from dataset import build_feature_cache
from evaluate import load_checkpoint, run_evaluation
from export import full_export_pipeline
from train import train

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("pipeline")

ALL_STAGES = ["extract", "label", "train", "evaluate", "export", "deploy"]

# ── Estado del pipeline ───────────────────────────────────────────────────────

STATE_FILE = CFG.model_dir / "pipeline_state.json"


def _load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {}


def _save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2))


def _mark_done(stage: str, meta: dict = {}) -> None:
    state = _load_state()
    state[stage] = {"done": True, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **meta}
    _save_state(state)
    log.info("✓ Stage '%s' completado", stage)


def _is_done(stage: str) -> bool:
    return _load_state().get(stage, {}).get("done", False)


# ── Stages ────────────────────────────────────────────────────────────────────

def stage_extract(force: bool = False) -> Path:
    """Stage 1: descarga / procesa videos → feature cache."""
    cache_path = CFG.feature_dir / f"features_{CFG.dataset}_w{CFG.window_sec}s.pkl"

    if _is_done("extract") and not force and cache_path.exists():
        log.info("Stage 'extract' ya completado. Usar --force para re-extraer.")
        return cache_path

    log.info("=== STAGE: extract ===")

    if not (CFG.data_dir / "UCF_Crime").exists() and not (CFG.data_dir / "RWF-2000").exists():
        log.error(
            "Dataset no encontrado en %s\n"
            "Descarga UCF-Crime desde:\n"
            "  https://www.crcv.ucf.edu/projects/real-world/\n"
            "  O via Kaggle: kaggle datasets download -d mission-ai/ucf-crime-dataset\n"
            "Y RWF-2000 desde:\n"
            "  https://github.com/tightness-research/RWF-2000\n"
            "Coloca los datos en: %s/UCF_Crime/ y %s/RWF-2000/",
            CFG.data_dir, CFG.data_dir, CFG.data_dir
        )
        raise FileNotFoundError(f"Datasets no encontrados en {CFG.data_dir}")

    cache = build_feature_cache(CFG, force=force)
    _mark_done("extract", {"cache_path": str(cache)})
    return cache


def stage_label(clips_dir: Path | None = None) -> Path | None:
    """Stage 2 (opcional): auto-labeling con Gemini para clips sin etiquetar."""
    if not CFG.gemini_api_key:
        log.info("Stage 'label' saltado (GEMINI_API_KEY no configurado)")
        return None

    if _is_done("label"):
        log.info("Stage 'label' ya completado.")
        out = CFG.data_dir / "gemini_labels.jsonl"
        return out if out.exists() else None

    log.info("=== STAGE: label (Gemini auto-labeling) ===")

    from label_assist import run_labeling
    target = clips_dir or (CFG.data_dir / "unlabeled")

    if not target.exists():
        log.info("Directorio de clips sin etiquetar no encontrado (%s). Stage saltado.", target)
        return None

    out_path = CFG.data_dir / "gemini_labels.jsonl"
    n = run_labeling(target, out_path)
    _mark_done("label", {"labels_generated": n, "output": str(out_path)})
    return out_path


def stage_train(cache_path: Path) -> Path:
    """Stage 3: entrenamiento de CrimeNet."""
    checkpoint = CFG.model_dir / "crimenet_best.pt"

    if _is_done("train") and checkpoint.exists():
        log.info("Stage 'train' ya completado.")
        return checkpoint

    log.info("=== STAGE: train ===")
    mlflow.set_tracking_uri(CFG.mlflow_uri)

    checkpoint = train(cache_path)
    _mark_done("train", {"checkpoint": str(checkpoint)})
    return checkpoint


def stage_evaluate(checkpoint: Path, cache_path: Path) -> dict:
    """Stage 4: evaluación en test set."""
    if _is_done("evaluate"):
        log.info("Stage 'evaluate' ya completado.")
        state = _load_state()
        return state.get("evaluate", {})

    log.info("=== STAGE: evaluate ===")
    mlflow.set_tracking_uri(CFG.mlflow_uri)

    model   = load_checkpoint(checkpoint)
    metrics = run_evaluation(model, cache_path)

    _mark_done("evaluate", metrics)

    # Umbral mínimo de calidad para pasar a export
    min_f1 = 0.65
    if metrics.get("test_f1", 0) < min_f1:
        log.warning(
            "F1 macro=%.3f < umbral mínimo %.2f. El modelo puede no estar listo para prod.",
            metrics["test_f1"], min_f1
        )
    return metrics


def stage_export(checkpoint: Path) -> bool:
    """Stage 5: export a ONNX + validación."""
    onnx_path = CFG.model_dir / CFG.onnx_name

    if _is_done("export") and onnx_path.exists():
        log.info("Stage 'export' ya completado.")
        return True

    log.info("=== STAGE: export ===")
    ok = full_export_pipeline(checkpoint)
    if ok:
        _mark_done("export", {"onnx_path": str(onnx_path)})
    return ok


def stage_deploy(model_volume: Path | None = None) -> bool:
    """
    Stage 6: despliega el modelo ONNX al volumen del ai_engine.

    En desarrollo: copia a ./data/models/ (misma ubicación, no-op).
    En producción Docker: apunta al volumen montado del ai_engine.
    """
    onnx_src  = CFG.model_dir / CFG.onnx_name
    meta_src  = CFG.model_dir / "crimenet_meta.json"

    if not onnx_src.exists():
        log.error("ONNX no encontrado: %s. Ejecuta el stage 'export' primero.", onnx_src)
        return False

    # Destino: volumen del ai_engine (en Docker: /models, en dev: ./data/models)
    dest_dir = model_volume or CFG.model_dir
    dest_dir.mkdir(parents=True, exist_ok=True)

    onnx_dst = dest_dir / CFG.onnx_name
    meta_dst = dest_dir / "crimenet_meta.json"

    if onnx_src != onnx_dst:
        shutil.copy2(onnx_src, onnx_dst)
        log.info("ONNX copiado: %s → %s", onnx_src, onnx_dst)

    if meta_src.exists() and meta_src != meta_dst:
        shutil.copy2(meta_src, meta_dst)

    log.info("=== STAGE: deploy ===")
    log.info("Modelo desplegado en: %s", dest_dir)
    log.info("Reinicia el ai_engine para cargar el nuevo modelo:")
    log.info("  docker compose restart ai_engine")

    _mark_done("deploy", {"dest": str(dest_dir)})
    return True


# ── Pipeline principal ────────────────────────────────────────────────────────

def run_pipeline(
    stages:       list[str],
    force:        bool = False,
    model_volume: Path | None = None,
) -> None:
    """Ejecuta los stages especificados en orden."""
    log.info("Pipeline: %s", " → ".join(stages))
    t_start = time.time()

    cache_path  = None
    checkpoint  = None

    for stage in stages:

        if stage == "extract":
            cache_path = stage_extract(force=force)

        elif stage == "label":
            stage_label()

        elif stage == "train":
            if cache_path is None:
                cache_path = CFG.feature_dir / f"features_{CFG.dataset}_w{CFG.window_sec}s.pkl"
            if not cache_path.exists():
                log.error("Cache no encontrado. Ejecuta 'extract' primero.")
                sys.exit(1)
            checkpoint = stage_train(cache_path)

        elif stage == "evaluate":
            if checkpoint is None:
                checkpoint = CFG.model_dir / "crimenet_best.pt"
            if cache_path is None:
                cache_path = CFG.feature_dir / f"features_{CFG.dataset}_w{CFG.window_sec}s.pkl"
            stage_evaluate(checkpoint, cache_path)

        elif stage == "export":
            if checkpoint is None:
                checkpoint = CFG.model_dir / "crimenet_best.pt"
            ok = stage_export(checkpoint)
            if not ok:
                log.error("Export fallido. Pipeline detenido.")
                sys.exit(1)

        elif stage == "deploy":
            ok = stage_deploy(model_volume)
            if not ok:
                sys.exit(1)

        else:
            log.error("Stage desconocido: %s. Opciones: %s", stage, ALL_STAGES)
            sys.exit(1)

    elapsed = time.time() - t_start
    log.info("Pipeline completado en %.1f minutos.", elapsed / 60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="MLOps pipeline para CrimeNet",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos:
  python pipeline.py                              # pipeline completo
  python pipeline.py extract train                # solo extracción + entrenamiento
  python pipeline.py --force extract              # re-extrae aunque el cache exista
  python pipeline.py evaluate export deploy       # evalúa, exporta y despliega
  python pipeline.py deploy --model-volume /models  # deploy a volumen externo
        """
    )
    parser.add_argument(
        "stages", nargs="*", default=ALL_STAGES,
        help=f"Stages a ejecutar (default: todos). Opciones: {ALL_STAGES}"
    )
    parser.add_argument("--force", action="store_true",
                        help="Re-ejecuta stages aunque ya estén completados")
    parser.add_argument("--model-volume", type=Path, default=None,
                        help="Ruta del volumen de modelos del ai_engine (deploy)")
    args = parser.parse_args()

    run_pipeline(args.stages, force=args.force, model_volume=args.model_volume)
