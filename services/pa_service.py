"""
PA (Public Address) service — decides whether to trigger speakers
and dispatches commands to the local_server via WebSocket.

Audio files are hosted on this server (config.PA_AUDIO_DIR, one .mp3
per category) and streamed to the speaker as base64 over the
"pa_voice"/"pa_broadcast" WS command — the speaker never needs its
own pre-loaded files. See routers/speakers.py for the manual trigger
endpoints and data/pa_audio/README.txt for how to add/replace audio.

Rules:
  - Speaker must be enabled in DB (default: disabled)
  - Alert targets one speaker (the one mapped to the camera)
  - Broadcast mode sends to all enabled speakers
  - Quiet hours suppress PA (23:00-06:00 UTC)
"""

from __future__ import annotations

import base64
import logging
from datetime import datetime, time as dtime, timezone
from pathlib import Path

log = logging.getLogger("pa_service")

SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}
MIN_PA_SEVERITY = "medium"
QUIET_START = dtime(23, 0)
QUIET_END = dtime(6, 0)

# Categorias que el modelo de IA puede emitir (services/ai_engine/schemas.py::CrimeType)
# mas dos categorias solo para disparo manual del operador (theft, vehicle_theft).
CRIME_MESSAGES: dict[str, str] = {
    "armed_threat": (
        "EMERGENCIA. Se ha detectado una amenaza armada en {location}. "
        "Evacue el area inmediatamente. Policia Nacional en camino. Busque refugio seguro."
    ),
    "robbery": (
        "ATENCION. Se ha detectado un posible robo en {location}. "
        "Las autoridades han sido notificadas. Abandone el area inmediatamente."
    ),
    "assault": (
        "ALERTA DE SEGURIDAD. Se ha detectado una agresion en {location}. "
        "Personal de seguridad en camino. Por favor mantenga distancia."
    ),
    "vandalism": (
        "ATENCION. Actividad de vandalismo detectada en {location}. "
        "Esta area esta siendo monitoreada. Las autoridades han sido alertadas."
    ),
    "intrusion": (
        "ALERTA. Intrusion detectada en zona restringida de {location}. "
        "Abandone el area inmediatamente. Autoridades notificadas."
    ),
    "suspicious": (
        "AVISO. Actividad sospechosa detectada en {location}. "
        "Por favor identifiquese ante el personal de seguridad."
    ),
    "theft": (
        "ATENCION. Se ha detectado un posible hurto en {location}. "
        "Esta zona esta bajo vigilancia. Seguridad en camino."
    ),
    "vehicle_theft": (
        "ATENCION. Se ha detectado un posible robo de vehiculo en {location}. "
        "No se mueva del lugar. Serenazgo en camino."
    ),
}


def _is_quiet_hours() -> bool:
    now = datetime.now(timezone.utc).time()
    if QUIET_START < QUIET_END:
        return QUIET_START <= now < QUIET_END
    return now >= QUIET_START or now < QUIET_END


def should_trigger_pa(severity: str, alert_type: str) -> bool:
    if _is_quiet_hours():
        log.info("PA suprimido (horario silencioso)")
        return False
    rank = SEVERITY_RANK.get(severity, 0)
    min_rank = SEVERITY_RANK.get(MIN_PA_SEVERITY, 2)
    return rank >= min_rank


def _audio_path(category: str) -> Path:
    from config import settings
    return Path(settings.PA_AUDIO_DIR) / f"{category}.mp3"


def audio_available(category: str) -> bool:
    return _audio_path(category).is_file()


def list_audio_status() -> dict[str, bool]:
    """Que categorias ya tienen un .mp3 subido en PA_AUDIO_DIR."""
    return {cat: audio_available(cat) for cat in CRIME_MESSAGES}


def get_audio_base64(category: str) -> str | None:
    """Lee data/pa_audio/{category}.mp3 y lo devuelve en base64, o None
    si el operador aun no subio el audio de esa categoria."""
    path = _audio_path(category)
    if not path.is_file():
        log.warning("Audio PA no encontrado para categoria '%s' (%s)", category, path)
        return None
    try:
        return base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError as e:
        log.error("Error leyendo audio PA '%s': %s", path, e)
        return None


async def dispatch_pa_for_alert(
    *,
    camera_id: str,
    alert_type: str,
    severity: str,
    location: str,
    alert_id: str,
) -> bool:
    from database import async_session
    from repositories.speaker_repo import SpeakerRepository
    from websocket_hub import ws_hub

    async with async_session() as db:
        repo = SpeakerRepository(db)
        speaker = await repo.get_by_camera(camera_id)

    if not speaker:
        log.debug("No hay altavoz para camera %s", camera_id)
        return False

    if not speaker.enabled:
        log.debug("Altavoz %s deshabilitado para camera %s", speaker.id, camera_id)
        return False

    audio_b64 = get_audio_base64(alert_type)
    if not audio_b64:
        log.warning(
            "PA omitido para alerta %s: falta data/pa_audio/%s.mp3", alert_id, alert_type
        )
        return False

    template = CRIME_MESSAGES.get(alert_type, CRIME_MESSAGES.get("suspicious", ""))
    message = template.format(location=location or "zona de vigilancia")

    command = {
        "type": "pa_voice",
        "speaker_id": speaker.id,
        "speaker_ip": speaker.ip,
        "speaker_port": speaker.port,
        "camera_id": camera_id,
        "alert_id": alert_id,
        "alert_type": alert_type,
        "audio_base64": audio_b64,
        "audio_format": "mp3",
        "tts_message": message,
        "volume": speaker.volume,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    await ws_hub.broadcast_pa_command(command)

    try:
        from core.events import publish
        await publish("vigilance:pa_command", command)
    except Exception:
        pass

    log.info("PA → %s (%s) para alerta %s", speaker.name, speaker.ip, alert_id)
    return True
