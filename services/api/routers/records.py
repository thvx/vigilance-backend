"""
services/api/routers/records.py
────────────────────────────────
Historical records endpoints for archived alerts, clips, and evidence.
  GET  /api/records                        — List records with filtering
  GET  /api/records/{id}                   — Record detail
  GET  /api/records/{id}/clip              — Video clip stream (mp4)
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import text

from routers.auth import CurrentUser, get_current_user

router = APIRouter()


# ── Response schemas ──────────────────────────────────────────────
class HistoricalRecord(BaseModel):
    id: str
    camera_id: str
    camera_name: str
    location: str
    crime_type: str
    severity: str
    confidence: float
    timestamp: str
    thumbnail_url: Optional[str] = None
    clip_url: Optional[str] = None
    pa_triggered: bool = False
    validation_status: str
    validated_by: Optional[str] = None
    validated_at: Optional[str] = None


class RecordsListResponse(BaseModel):
    data: list[HistoricalRecord]
    total: int
    page: int
    page_size: int


# ── Endpoints ─────────────────────────────────────────────────────
@router.get("", response_model=RecordsListResponse)
async def list_records(
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
    camera_id: Optional[str] = Query(None),
    crime_type: Optional[list[str]] = Query(None),
    severity: Optional[list[str]] = Query(None),
    validation: Optional[list[str]] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    """
    List historical records (archived alerts with evidence).
    Same filters as /api/alerts but includes archived data.
    """
    conditions = ["1=1"]
    params: dict = {}

    if camera_id:
        conditions.append("(camera_id = :camera_id OR camera_name ILIKE :cam_search OR location ILIKE :cam_search)")
        params["camera_id"] = camera_id
        params["cam_search"] = f"%{camera_id}%"

    if crime_type:
        conditions.append("crime_type = ANY(:crime_types)")
        params["crime_types"] = crime_type

    if severity:
        conditions.append("severity = ANY(:severities)")
        params["severities"] = severity

    if validation:
        conditions.append("validation_status = ANY(:validations)")
        params["validations"] = validation

    if date_from:
        conditions.append("timestamp >= :date_from")
        params["date_from"] = date_from

    if date_to:
        conditions.append("timestamp <= :date_to")
        params["date_to"] = date_to

    if search:
        conditions.append("(camera_name ILIKE :search OR location ILIKE :search OR crime_type ILIKE :search)")
        params["search"] = f"%{search}%"

    where_clause = " AND ".join(conditions)
    offset = (page - 1) * page_size

    count_sql = f"SELECT COUNT(*) FROM alerts WHERE {where_clause}"
    data_sql = f"""
        SELECT * FROM alerts
        WHERE {where_clause}
        ORDER BY timestamp DESC
        LIMIT :limit OFFSET :offset
    """
    params["limit"] = page_size
    params["offset"] = offset

    async with request.app.state.db_session() as session:
        total = (await session.execute(text(count_sql), params)).scalar() or 0
        rows = (await session.execute(text(data_sql), params)).mappings().all()

    records = [_row_to_record(r) for r in rows]
    return RecordsListResponse(
        data=records,
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{record_id}", response_model=HistoricalRecord)
async def get_record(
    record_id: str,
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
):
    """Returns a single record with all metadata."""
    sql = "SELECT * FROM alerts WHERE id = :id"

    async with request.app.state.db_session() as session:
        row = (await session.execute(text(sql), {"id": record_id})).mappings().first()

    if not row:
        raise HTTPException(status_code=404, detail="Record not found")

    return _row_to_record(row)


@router.get("/{record_id}/clip")
async def get_record_clip(
    record_id: str,
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
):
    """
    Stream the video clip for a record.
    Returns MP4 video stream.
    """
    sql = "SELECT clip_url FROM alerts WHERE id = :id"

    async with request.app.state.db_session() as session:
        row = (await session.execute(text(sql), {"id": record_id})).scalar()

    if not row:
        raise HTTPException(status_code=404, detail="Record not found")

    if not row:
        raise HTTPException(status_code=404, detail="Clip not available")

    # In production: download from MinIO and stream
    # For now, return a placeholder error
    raise HTTPException(
        status_code=501,
        detail="Clip streaming not yet implemented—configure MinIO S3 backend"
    )

    # Example with MinIO (commented out—requires minio library):
    # from minio import Minio
    # minio_client = Minio(...)
    # try:
    #     response = minio_client.get_object("alerts", clip_url)
    #     return StreamingResponse(response, media_type="video/mp4")
    # except Exception as e:
    #     raise HTTPException(status_code=500, detail=str(e))


# ── Helper functions ─────────────────────────────────────────────
def _row_to_record(row) -> HistoricalRecord:
    """Convert database row to HistoricalRecord."""
    return HistoricalRecord(
        id=row.id,
        camera_id=row.camera_id,
        camera_name=row.camera_name,
        location=row.location,
        crime_type=row.crime_type,
        severity=row.severity,
        confidence=float(row.confidence or 0),
        timestamp=row.timestamp.isoformat() if hasattr(row.timestamp, 'isoformat') else str(row.timestamp),
        thumbnail_url=row.thumbnail_url,
        clip_url=row.clip_url,
        pa_triggered=row.pa_triggered or False,
        validation_status=row.validation_status or "pending",
        validated_by=row.validated_by,
        validated_at=row.validated_at.isoformat() if row.validated_at and hasattr(row.validated_at, 'isoformat') else None,
    )
