"""
services/alert_engine/pa_trigger.py
─────────────────────────────────────
Public Address (perifoneo) trigger.
Determines whether an alert warrants an automatic PA announcement
and generates the announcement text.

In production, integrate with a TTS API or pre-recorded audio files
served to the PA system via HTTP/SIP.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone, time as dtime

from shared.schemas import AlertEvent, CrimeType, PA_AUTO_TRIGGER_SEVERITIES, Severity

log = logging.getLogger(__name__)

# Quiet hours: no PA announcements (adjust to local ordinance)
QUIET_START = dtime(23, 0)
QUIET_END   = dtime(6, 0)

CRIME_MESSAGES: dict[CrimeType, str] = {
    CrimeType.ARMED_THREAT: (
        "ATENCIÓN. Se ha detectado una situación de alto riesgo en {location}. "
        "Manténgase alejado del área. Las autoridades han sido notificadas."
    ),
    CrimeType.ROBBERY: (
        "ATENCIÓN. Se reporta un incidente de seguridad en {location}. "
        "Por favor colabore con las autoridades."
    ),
    CrimeType.ASSAULT: (
        "ATENCIÓN. Se ha detectado una situación de riesgo en {location}. "
        "Las autoridades están en camino."
    ),
    CrimeType.VANDALISM: (
        "AVISO. Se ha detectado actividad sospechosa en {location}. "
        "Personal de seguridad ha sido alertado."
    ),
    CrimeType.INTRUSION: (
        "AVISO. Se ha detectado acceso no autorizado en {location}."
    ),
    CrimeType.SUSPICIOUS: (
        "AVISO. Se ha detectado actividad inusual en {location}."
    ),
}


class PATrigger:
    """Decides whether to trigger PA and builds the announcement."""

    def should_trigger(self, alert: AlertEvent) -> bool:
        if alert.severity not in PA_AUTO_TRIGGER_SEVERITIES:
            return False
        if self._is_quiet_hours():
            log.info("PA suppressed (quiet hours) for alert %s", alert.alert_id)
            return False
        return True

    def build_message(self, alert: AlertEvent) -> str:
        template = CRIME_MESSAGES.get(alert.crime_type, CRIME_MESSAGES[CrimeType.SUSPICIOUS])
        return template.format(location=alert.location)

    @staticmethod
    def _is_quiet_hours() -> bool:
        now = datetime.now(timezone.utc).time()
        if QUIET_START < QUIET_END:
            return QUIET_START <= now < QUIET_END
        return now >= QUIET_START or now < QUIET_END
