"""
services/training/label_assist.py
───────────────────────────────────
Auto-labeling de clips de vigilancia usando Gemini Vision API.

Caso de uso: tienes clips de cámaras sin etiquetar. Este módulo muestrea
N frames del clip, los envía a Gemini con un prompt estructurado, y retorna
el tipo de crimen más probable con confianza estimada.

Los labels generados se guardan en un archivo JSONL para revisión humana
antes de incorporarlos al dataset de entrenamiento.

Uso:
  GEMINI_API_KEY=... python label_assist.py --clips data/raw/unlabeled/ --out data/gemini_labels.jsonl
"""
from __future__ import annotations

import argparse
import base64
import json
import logging
import time
from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np

from config import CFG

log = logging.getLogger("label_assist")

VALID_LABELS = set(CFG.crime_labels) | {"normal"}

SYSTEM_PROMPT = """Eres un sistema experto de análisis de seguridad para cámaras de videovigilancia municipal.
Tu tarea es analizar frames de cámaras CCTV e identificar si hay actividad criminal o sospechosa.

Clasifica la actividad en UNO de estos tipos:
- armed_threat: amenaza con arma (cuchillo, pistola, objeto peligroso)
- robbery: robo, asalto a mano armada, arrebato
- assault: agresión física, pelea, golpes entre personas
- vandalism: daño a propiedad, grafiti, destrucción
- intrusion: acceso no autorizado a zona restringida, allanamiento
- suspicious: comportamiento sospechoso sin delito claro (merodeando, vigilando, etc.)
- normal: actividad cotidiana sin indicios de peligro

Responde SOLO con JSON válido, sin texto adicional:
{
  "label": "<uno de los tipos arriba>",
  "confidence": <0.0 a 1.0>,
  "reason": "<explicación breve de máximo 1 oración>",
  "key_observations": ["<obs1>", "<obs2>"]
}"""


class LabelResult(NamedTuple):
    label:            str
    confidence:       float
    reason:           str
    key_observations: list[str]
    clip_path:        str
    frame_count:      int


def _encode_frame(frame: np.ndarray) -> str:
    """Convierte frame BGR a base64 JPEG para enviar a Gemini."""
    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return base64.b64encode(buf.tobytes()).decode("utf-8")


def _sample_clip_frames(video_path: Path, n_frames: int = 3) -> list[np.ndarray]:
    """Muestrea N frames del clip (inicio, medio, final)."""
    cap   = cv2.VideoCapture(str(video_path))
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


def _parse_gemini_response(text: str) -> dict | None:
    """Extrae JSON de la respuesta de Gemini (puede contener markdown)."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text  = "\n".join(lines[1:-1])
    try:
        data = json.loads(text)
        if data.get("label") not in VALID_LABELS:
            log.warning("Label desconocido en respuesta Gemini: %s", data.get("label"))
            return None
        data["confidence"] = float(data.get("confidence", 0.5))
        return data
    except (json.JSONDecodeError, ValueError):
        log.warning("Respuesta Gemini no es JSON válido: %s", text[:200])
        return None


def label_clip(video_path: Path, client) -> LabelResult | None:
    """
    Envía frames de un clip a Gemini y retorna el label generado.

    Args:
        video_path: ruta al archivo de video
        client:     instancia de google.generativeai.GenerativeModel
    """
    frames = _sample_clip_frames(video_path, n_frames=3)
    if not frames:
        log.warning("No se pudieron extraer frames de %s", video_path.name)
        return None

    # Construir partes del mensaje: texto + imágenes intercaladas
    import google.generativeai as genai
    from google.generativeai.types import content_types

    parts = [SYSTEM_PROMPT, "\n\nAnaliza estos frames de la cámara de vigilancia:\n"]
    for i, frame in enumerate(frames):
        parts.append(f"\n[Frame {i+1} de {len(frames)}]:\n")
        # Gemini acepta imágenes como PIL Image o bytes
        from PIL import Image
        import io
        _, buf = cv2.imencode(".jpg", frame)
        pil_img = Image.open(io.BytesIO(buf.tobytes()))
        parts.append(pil_img)

    try:
        response = client.generate_content(parts)
        data     = _parse_gemini_response(response.text)
        if data is None:
            return None

        return LabelResult(
            label            = data["label"],
            confidence       = data["confidence"],
            reason           = data.get("reason", ""),
            key_observations = data.get("key_observations", []),
            clip_path        = str(video_path),
            frame_count      = len(frames),
        )
    except Exception as exc:
        log.error("Error en llamada Gemini para %s: %s", video_path.name, exc)
        return None


def run_labeling(clips_dir: Path, output_path: Path, cfg=CFG) -> int:
    """
    Procesa todos los clips en `clips_dir` y guarda labels en `output_path` (JSONL).
    Retorna el número de clips etiquetados con éxito.
    """
    if not cfg.gemini_api_key:
        raise ValueError("GEMINI_API_KEY no configurado en .env")

    import google.generativeai as genai
    genai.configure(api_key=cfg.gemini_api_key)
    client = genai.GenerativeModel(cfg.gemini_model)

    video_exts = {".mp4", ".avi", ".mov", ".mkv"}
    clips      = sorted(p for p in clips_dir.rglob("*") if p.suffix.lower() in video_exts)

    if not clips:
        log.warning("No se encontraron videos en %s", clips_dir)
        return 0

    log.info("Etiquetando %d clips con Gemini (%s)...", len(clips), cfg.gemini_model)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    success = 0
    with open(output_path, "a") as out_f:
        for i, clip_path in enumerate(clips):
            log.info("  [%d/%d] %s", i + 1, len(clips), clip_path.name)

            result = label_clip(clip_path, client)
            if result is None:
                continue

            record = {
                "clip_path":        result.clip_path,
                "label":            result.label,
                "confidence":       result.confidence,
                "reason":           result.reason,
                "key_observations": result.key_observations,
                "source":           "gemini",
                "model":            cfg.gemini_model,
            }
            out_f.write(json.dumps(record, ensure_ascii=False) + "\n")
            out_f.flush()
            success += 1

            # Rate limiting: Gemini Flash tiene 15 RPM en tier gratuito
            if (i + 1) % cfg.gemini_batch_size == 0:
                log.info("  Pausa de 60s (rate limit)...")
                time.sleep(60)
            else:
                time.sleep(0.5)

    log.info("Etiquetado completo: %d/%d clips", success, len(clips))
    return success


def load_gemini_labels(jsonl_path: Path, min_confidence: float = 0.7) -> list[dict]:
    """
    Carga labels de Gemini filtrados por confianza mínima.
    Los labels "normal" se excluyen (no son clases de crimen).
    """
    records = []
    with open(jsonl_path) as f:
        for line in f:
            r = json.loads(line.strip())
            if r["label"] == "normal":
                continue
            if r["confidence"] < min_confidence:
                continue
            records.append(r)
    log.info("Labels Gemini cargados: %d registros (min_conf=%.2f)", len(records), min_confidence)
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--clips", type=Path, required=True, help="Directorio con clips sin etiquetar")
    parser.add_argument("--out",   type=Path, default=Path("data/gemini_labels.jsonl"))
    parser.add_argument("--min-confidence", type=float, default=0.7)
    args = parser.parse_args()

    n = run_labeling(args.clips, args.out)
    print(f"\n{n} clips etiquetados → {args.out}")
