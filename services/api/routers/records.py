"""
services/api/routers/records.py
────────────────────────────────
Historical records endpoints (modo MOCK estable con filtros correctos)
"""

from __future__ import annotations

from typing import Optional, List
from fastapi import APIRouter, Query
from pydantic import BaseModel

from mock_data import generate_mock_alerts

router = APIRouter(prefix="/api/records", tags=["records"])


# 🔥 GENERAR UNA SOLA VEZ (CLAVE)
MOCK_RECORDS = generate_mock_alerts(200)


# ── Schemas ──────────────────────────────────────────────

class HistoricalRecord(BaseModel):
    id: str
    camera_id: str
    camera_name: str
    location: str
    crime_type: str

    severity: Optional[str] = "medium"
    confidence: float = 0.0
    timestamp: str

    thumbnail_url: Optional[str] = None
    clip_url: Optional[str] = None
    pa_triggered: bool = False

    validation_status: Optional[str] = "pending"
    validated_by: Optional[str] = None
    validated_at: Optional[str] = None


class RecordsListResponse(BaseModel):
    data: List[HistoricalRecord]
    total: int
    page: int
    page_size: int


# ── 🧠 MAPEO ESPAÑOL → INGLÉS (FIX PRINCIPAL) ─────────────────

CRIME_MAP = {
    "robo": "robbery",
    "hurto": "theft",
    "agresion": "assault",
    "vandalismo": "vandalism",

    # fallback por si ya viene en inglés
    "robbery": "robbery",
    "theft": "theft",
    "assault": "assault",
    "vandalism": "vandalism",
}


# ── Helpers ──────────────────────────────────────────────

def parse_csv(param: Optional[str]) -> Optional[List[str]]:
    if not param:
        return None
    return [p.strip().lower() for p in param.split(",") if p.strip()]


def map_crime_types(types: Optional[List[str]]) -> Optional[List[str]]:
    """Convierte crime_types del frontend (ES) a formato mock (EN)"""
    if not types:
        return None
    return [CRIME_MAP.get(t, t) for t in types]


# ── ENDPOINT PRINCIPAL ─────────────────────────────────

@router.get("", response_model=RecordsListResponse)
async def list_records(
    camera_id: Optional[str] = None,
    crime_type: Optional[str] = None,
    severity: Optional[str] = None,
    validation: Optional[str] = None,
    search: Optional[str] = None,

    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    records = MOCK_RECORDS  # 🔥 YA NO SE REGENERA

    # ── PARSE ─────────────────
    crime_types_raw = parse_csv(crime_type)
    crime_types = map_crime_types(crime_types_raw)  # 🔥 FIX AQUÍ

    severities = parse_csv(severity)
    validations = parse_csv(validation)

    # ── DEBUG ─────────────────
    print("🔥 FILTER DEBUG:")
    print("crime_types (raw):", crime_types_raw)
    print("crime_types (mapped):", crime_types)
    print("validation:", validations)
    print("search:", search)

    # ── FILTROS BACKEND ─────────────────

    def match(record):

        if camera_id and record.get("camera_id") != camera_id:
            return False

        # 🔥 FIX CRIME TYPE (YA MAPEADO)
        if crime_types:
            record_type = record.get("crime_type", "").lower()
            if record_type not in crime_types:
                return False

        if severities:
            record_severity = record.get("severity", "medium").lower()
            if record_severity not in severities:
                return False

        # 🔥 FIX VALIDATION
        if validations:
            record_status = record.get("validation_status", "pending").lower()
            if record_status not in validations:
                return False

        # 🔥 SEARCH
        if search:
            s = search.lower()
            if not (
                s in record.get("camera_name", "").lower()
                or s in record.get("location", "").lower()
                or s in record.get("crime_type", "").lower()
                or s in record.get("id", "").lower()
            ):
                return False

        return True

    filtered = list(filter(match, records))

    # ── PAGINACIÓN ─────────────────

    total = len(filtered)

    start = (page - 1) * page_size
    end = start + page_size

    paginated = filtered[start:end]

    return RecordsListResponse(
        data=paginated,
        total=total,
        page=page,
        page_size=page_size,
    )


# ── DETALLE ─────────────────────────────────────────────

@router.get("/{record_id}", response_model=HistoricalRecord)
async def get_record(record_id: str):
    for r in MOCK_RECORDS:
        if r.get("id") == record_id:
            return r

    return {"detail": "Record not found"}