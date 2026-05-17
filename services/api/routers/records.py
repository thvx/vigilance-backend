"""
services/api/routers/records.py
────────────────────────────────
Historical records endpoints (modo MOCK estable con filtros correctos)
"""

from __future__ import annotations

from typing import Optional, List
from fastapi import APIRouter, Query
from pydantic import BaseModel

from mock_data import generate_mock_alerts  # ← fix: sin "services.api."

router = APIRouter(prefix="/api/records", tags=["records"])

MOCK_RECORDS = generate_mock_alerts(200)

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

CRIME_MAP = {
    "robo": "robbery",
    "hurto": "theft",
    "agresion": "assault",
    "vandalismo": "vandalism",
    "robbery": "robbery",
    "theft": "theft",
    "assault": "assault",
    "vandalism": "vandalism",
}

def parse_csv(param: Optional[str]) -> Optional[List[str]]:
    if not param:
        return None
    return [p.strip().lower() for p in param.split(",") if p.strip()]

def map_crime_types(types: Optional[List[str]]) -> Optional[List[str]]:
    if not types:
        return None
    return [CRIME_MAP.get(t, t) for t in types]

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
    records = MOCK_RECORDS

    crime_types_raw = parse_csv(crime_type)
    crime_types = map_crime_types(crime_types_raw)
    severities = parse_csv(severity)
    validations = parse_csv(validation)

    def match(record):
        if camera_id and record.get("camera_id") != camera_id:
            return False
        if crime_types:
            if record.get("crime_type", "").lower() not in crime_types:
                return False
        if severities:
            if record.get("severity", "medium").lower() not in severities:
                return False
        if validations:
            if record.get("validation_status", "pending").lower() not in validations:
                return False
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
    total = len(filtered)
    start = (page - 1) * page_size
    paginated = filtered[start:start + page_size]

    return RecordsListResponse(
        data=paginated,
        total=total,
        page=page,
        page_size=page_size,
    )

@router.get("/{record_id}", response_model=HistoricalRecord)
async def get_record(record_id: str):
    for r in MOCK_RECORDS:
        if r.get("id") == record_id:
            return r
    return {"detail": "Record not found"}