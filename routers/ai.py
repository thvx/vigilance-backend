"""
/api/v1/ai — AI engine status, metrics and control.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from auth import require_any_authenticated
from services.ai_engine.pipeline import ai_pipeline

router = APIRouter(dependencies=[Depends(require_any_authenticated)])


@router.get("/status")
async def get_ai_status():
    return {
        **ai_pipeline.get_status(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/metrics")
async def get_ai_metrics():
    status = ai_pipeline.get_status()

    classifier = status.get("classifier", {})
    total_preds = classifier.get("total_predictions", 0)
    total_anomalies = classifier.get("total_anomalies", 0)
    anomaly_rate = total_anomalies / total_preds if total_preds > 0 else 0

    return {
        "engine_status": status.get("status", "unknown"),
        "total_frames_processed": status.get("total_frames_fed", 0),
        "total_predictions": total_preds,
        "total_anomalies_detected": total_anomalies,
        "anomaly_rate": round(anomaly_rate, 4),
        "classifier": {
            "model": "yolo11n + mobilenet_v2 + lstm",
            "device": classifier.get("device", ""),
            "ready": classifier.get("ready", False),
            "avg_inference_ms": classifier.get("avg_inference_ms", 0),
            "predictions": classifier.get("total_predictions", 0),
            "cameras_buffered": classifier.get("cameras_buffered", 0),
        },
        "clip_buffers": status.get("clip_buffers", {}),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
