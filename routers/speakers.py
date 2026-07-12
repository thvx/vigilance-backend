"""
/api/v1/speakers — speaker management, connectivity testing, PA control.

All speakers are disabled by default. Operators enable them from the dashboard.
Alerts target one speaker at a time unless broadcast mode is used.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from auth import require_operator, require_any_authenticated
from core.dependencies import get_speaker_repo
from repositories import SpeakerRepository
from services.pa_service import CRIME_MESSAGES, get_audio_base64, list_audio_status
from websocket_hub import ws_hub

router = APIRouter()


def _speaker_dict(s) -> dict:
    return {
        "id": s.id,
        "camera_id": s.camera_id,
        "name": s.name,
        "ip": s.ip,
        "port": s.port,
        "server_local_id": s.server_local_id,
        "enabled": s.enabled,
        "status": s.status,
        "last_ping_ms": s.last_ping_ms,
        "last_ping_at": s.last_ping_at.isoformat() if s.last_ping_at else None,
        "volume": s.volume,
    }


# ── List ──────────────────────────────────────────────────────────

@router.get("", dependencies=[Depends(require_any_authenticated)])
async def list_speakers(repo: SpeakerRepository = Depends(get_speaker_repo)):
    speakers = await repo.get_all()
    return {"speakers": [_speaker_dict(s) for s in speakers], "total": len(speakers)}


# ── Enable / Disable ─────────────────────────────────────────────

class EnablePayload(BaseModel):
    enabled: bool


@router.patch("/{speaker_id}/enable", dependencies=[Depends(require_operator)])
async def toggle_speaker(
    speaker_id: str,
    payload: EnablePayload,
    repo: SpeakerRepository = Depends(get_speaker_repo),
):
    speaker = await repo.set_enabled(speaker_id, payload.enabled)
    if not speaker:
        raise HTTPException(status_code=404, detail="Altavoz no encontrado")
    return _speaker_dict(speaker)


# ── Volume ────────────────────────────────────────────────────────

class VolumePayload(BaseModel):
    volume: int


@router.patch("/{speaker_id}/volume", dependencies=[Depends(require_operator)])
async def set_volume(
    speaker_id: str,
    payload: VolumePayload,
    repo: SpeakerRepository = Depends(get_speaker_repo),
):
    speaker = await repo.set_volume(speaker_id, payload.volume)
    if not speaker:
        raise HTTPException(status_code=404, detail="Altavoz no encontrado")
    return _speaker_dict(speaker)


# ── Test Connectivity ─────────────────────────────────────────────

@router.post("/{speaker_id}/test", dependencies=[Depends(require_operator)])
async def test_speaker(
    speaker_id: str,
    repo: SpeakerRepository = Depends(get_speaker_repo),
):
    speaker = await repo.get_by_id(speaker_id)
    if not speaker:
        raise HTTPException(status_code=404, detail="Altavoz no encontrado")

    await ws_hub.broadcast_pa_command({
        "type": "speaker_test",
        "speaker_id": speaker_id,
        "speaker_ip": speaker.ip,
        "speaker_port": speaker.port,
    })

    return {
        "status": "test_requested",
        "speaker_id": speaker_id,
        "message": "Test de conectividad enviado al servidor local",
    }


@router.post("/test-all", dependencies=[Depends(require_operator)])
async def test_all_speakers(repo: SpeakerRepository = Depends(get_speaker_repo)):
    speakers = await repo.get_all()
    targets = [{"speaker_id": s.id, "speaker_ip": s.ip, "speaker_port": s.port} for s in speakers]

    await ws_hub.broadcast_pa_command({
        "type": "speaker_test_all",
        "speakers": targets,
    })

    return {"status": "test_requested", "count": len(targets)}


# ── PA audio categories ───────────────────────────────────────────

@router.get("/pa-categories", dependencies=[Depends(require_any_authenticated)])
async def get_pa_categories():
    """Categorias disponibles para perifoneo manual + si ya tienen
    audio subido en PA_AUDIO_DIR (ver data/pa_audio/README.txt)."""
    status_map = list_audio_status()
    return {
        "categories": [
            {"id": cat, "available": status_map[cat]}
            for cat in CRIME_MESSAGES
        ]
    }


# ── Play Audio (single speaker) ──────────────────────────────────

class PlayPayload(BaseModel):
    category: str | None = None
    alert_type: str | None = None  # compat: mismo campo usado por el disparo automatico


def _resolve_category(payload: "PlayPayload") -> str:
    category = payload.category or payload.alert_type
    if not category or category not in CRIME_MESSAGES:
        raise HTTPException(
            status_code=400,
            detail=f"Categoria invalida. Usa una de: {', '.join(CRIME_MESSAGES)}",
        )
    return category


def _require_audio(category: str) -> str:
    audio_b64 = get_audio_base64(category)
    if not audio_b64:
        raise HTTPException(
            status_code=400,
            detail=f"No hay audio subido para '{category}'. Sube data/pa_audio/{category}.mp3",
        )
    return audio_b64


@router.post("/{speaker_id}/play", dependencies=[Depends(require_operator)])
async def play_on_speaker(
    speaker_id: str,
    payload: PlayPayload,
    repo: SpeakerRepository = Depends(get_speaker_repo),
):
    speaker = await repo.get_by_id(speaker_id)
    if not speaker:
        raise HTTPException(status_code=404, detail="Altavoz no encontrado")
    if not speaker.enabled:
        raise HTTPException(status_code=400, detail="Altavoz deshabilitado")

    category = _resolve_category(payload)
    audio_b64 = _require_audio(category)

    await ws_hub.broadcast_pa_command({
        "type": "pa_voice",
        "speaker_id": speaker_id,
        "speaker_ip": speaker.ip,
        "speaker_port": speaker.port,
        "audio_base64": audio_b64,
        "audio_format": "mp3",
        "volume": speaker.volume,
    })

    return {"status": "play_sent", "speaker": speaker.name, "category": category}


# ── Play on the speaker mapped to a camera (modo "camara seleccionada") ──

@router.post("/by-camera/{camera_id}/play", dependencies=[Depends(require_operator)])
async def play_on_camera_speaker(
    camera_id: str,
    payload: PlayPayload,
    repo: SpeakerRepository = Depends(get_speaker_repo),
):
    speaker = await repo.get_by_camera(camera_id)
    if not speaker:
        raise HTTPException(status_code=404, detail="Esta camara no tiene altavoz asociado")
    if not speaker.enabled:
        raise HTTPException(status_code=400, detail="Altavoz deshabilitado")

    category = _resolve_category(payload)
    audio_b64 = _require_audio(category)

    await ws_hub.broadcast_pa_command({
        "type": "pa_voice",
        "speaker_id": speaker.id,
        "speaker_ip": speaker.ip,
        "speaker_port": speaker.port,
        "camera_id": camera_id,
        "audio_base64": audio_b64,
        "audio_format": "mp3",
        "volume": speaker.volume,
    })

    return {"status": "play_sent", "speaker": speaker.name, "category": category}


# ── Broadcast (all enabled speakers — modo "todos los altavoces") ────

@router.post("/broadcast", dependencies=[Depends(require_operator)])
async def broadcast_audio(
    payload: PlayPayload,
    repo: SpeakerRepository = Depends(get_speaker_repo),
):
    enabled = await repo.get_enabled()
    if not enabled:
        raise HTTPException(status_code=400, detail="No hay altavoces habilitados")

    category = _resolve_category(payload)
    audio_b64 = _require_audio(category)

    targets = [
        {"speaker_id": s.id, "speaker_ip": s.ip, "speaker_port": s.port, "volume": s.volume}
        for s in enabled
    ]

    await ws_hub.broadcast_pa_command({
        "type": "pa_broadcast",
        "speakers": targets,
        "audio_base64": audio_b64,
        "audio_format": "mp3",
    })

    return {"status": "broadcast_sent", "count": len(targets), "category": category}


# ── Voice Relay (send audio data to speaker) ──────────────────────

class VoicePayload(BaseModel):
    audio_base64: str
    format: str = "wav"


@router.post("/{speaker_id}/voice", dependencies=[Depends(require_operator)])
async def voice_to_speaker(
    speaker_id: str,
    payload: VoicePayload,
    repo: SpeakerRepository = Depends(get_speaker_repo),
):
    speaker = await repo.get_by_id(speaker_id)
    if not speaker:
        raise HTTPException(status_code=404, detail="Altavoz no encontrado")
    if not speaker.enabled:
        raise HTTPException(status_code=400, detail="Altavoz deshabilitado")

    await ws_hub.broadcast_pa_command({
        "type": "pa_voice",
        "speaker_id": speaker_id,
        "speaker_ip": speaker.ip,
        "speaker_port": speaker.port,
        "audio_base64": payload.audio_base64,
        "audio_format": payload.format,
        "volume": speaker.volume,
    })

    return {"status": "voice_sent", "speaker": speaker.name}


# ── Receive ping results from local_server ────────────────────────

class PingResult(BaseModel):
    speaker_id: str
    status: str
    latency_ms: float | None = None


@router.post("/ping-result")
async def receive_ping_result(
    payload: PingResult,
    repo: SpeakerRepository = Depends(get_speaker_repo),
):
    await repo.update_ping(payload.speaker_id, payload.status, payload.latency_ms)
    return {"status": "ok"}
