"""
services/api/routers/alerts.py
───────────────────────────────
Alert CRUD endpoints with advanced filtering:
  GET  /api/alerts              — list/filter historical alerts
  GET  /api/alerts/active       — active alerts (last 24h, unresolved)
  GET  /api/alerts/{id}         — alert detail
  PATCH /api/alerts/{id}/validate — validate/reject alert
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from routers.auth import CurrentUser, get_current_user, require_role

router = APIRouter()


# ── Response schemas ──────────────────────────────────────────────
class AlertOut(BaseModel):
    """Información completa de una alerta de seguridad."""
    id:                str
    camera_id:         str
    camera_name:       str
    location:          str
    crime_type:        str
    severity:          str
    confidence:        float
    timestamp:         str
    thumbnail_url:     Optional[str]
    clip_url:          Optional[str]
    pa_triggered:      bool
    related_cameras:   list[str]
    validation_status: str
    validated_by:      Optional[str]
    validated_at:      Optional[str]

    class Config:
        json_schema_extra = {
            "example": {
                "id": "alert-2026-0342",
                "camera_id": "CAM001",
                "camera_name": "Entrada Principal",
                "location": "Av. Principal, Centro",
                "crime_type": "assault",
                "severity": "high",
                "confidence": 0.94,
                "timestamp": "2026-04-03T14:35:22.123456Z",
                "thumbnail_url": "/alerts/2026-0342/thumb.jpg",
                "clip_url": "/alerts/2026-0342/clip.mp4",
                "pa_triggered": True,
                "related_cameras": ["CAM002", "CAM003"],
                "validation_status": "pending",
                "validated_by": None,
                "validated_at": None
            }
        }


class ValidationPatch(BaseModel):
    """Solicitud para validar o rechazar una alerta."""
    status: str = Field(..., description="confirmed (alerta confirmada) | false_positive (falsa alarma)")


# ── Endpoints ─────────────────────────────────────────────────────
@router.get("/active", response_model=list[AlertOut], summary="Alertas activas (últimas 24h)")
async def get_active_alerts(
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
):
    """Retorna alertas sin resolver de las últimas 24 horas, ordenadas por antigüedad (máx 200)."""
    sql = """
        SELECT * FROM alerts
        WHERE timestamp > NOW() - INTERVAL '24 hours'
          AND validation_status = 'pending'
        ORDER BY timestamp DESC
        LIMIT 200
    """
    async with request.app.state.db_session() as session:
        rows = (await session.execute(text(sql))).mappings().all()
    return [_row_to_alert(r) for r in rows]


@router.get("", response_model=dict, summary="Búsqueda avanzada de alertas")
async def list_alerts(
    request:    Request,
    _user:      CurrentUser = Depends(get_current_user),
    camera_id:  Optional[str] = Query(None, description="ID o nombre de cámara"),
    crime_type: Optional[list[str]] = Query(None, description="assault, robbery, armed_threat, vandalism, intrusion, suspicious"),
    severity:   Optional[list[str]] = Query(None, description="critical, high, medium, low"),
    validation: Optional[list[str]] = Query(None, description="pending, confirmed, false_positive"),
    date_from:  Optional[str] = Query(None, description="ISO 8601 (2026-04-01)"),
    date_to:    Optional[str] = Query(None, description="ISO 8601 (2026-04-03)"),
    search:     Optional[str] = Query(None, description="Búsqueda por ID, cámara o ubicación"),
    page:       int = Query(1, description="Página (desde 1)", ge=1),
    page_size:  int = Query(50, description="Registros por página (1-200)", ge=1, le=200),
):
    """Búsqueda de alertas con filtros avanzados, rango de fechas y paginación. Retorna {total, page, page_size, items}."""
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
        conditions.append(
            "(camera_id ILIKE :search OR camera_name ILIKE :search OR location ILIKE :search OR id::text ILIKE :search)"
        )
        params["search"] = f"%{search}%"

    where = " AND ".join(conditions)
    offset = (page - 1) * page_size
    params.update({"limit": page_size, "offset": offset})

    async with request.app.state.db_session() as session:
        total = (await session.execute(
            text(f"SELECT COUNT(*) FROM alerts WHERE {where}"),
            params,
        )).scalar()

        rows = (await session.execute(
            text(f"SELECT * FROM alerts WHERE {where} ORDER BY timestamp DESC LIMIT :limit OFFSET :offset"),
            params,
        )).mappings().all()

    return {
        "total":     total,
        "page":      page,
        "page_size": page_size,
        "items":     [_row_to_alert(r) for r in rows],
    }


@router.get("/{alert_id}", response_model=AlertOut, summary="Obtener detalles de una alerta")
async def get_alert(
    alert_id: str,
    request:  Request,
    _user:    CurrentUser = Depends(get_current_user),
):
    """Retorna información completa de una alerta específica incluyendo metadatos y evidencia."""
    async with request.app.state.db_session() as session:
        row = (await session.execute(
            text("SELECT * FROM alerts WHERE id = :id"),
            {"id": alert_id},
        )).mappings().fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Alert not found")
    return _row_to_alert(row)


@router.patch("/{alert_id}/validate", response_model=AlertOut, summary="Validar o rechazar una alerta")
async def validate_alert(
    alert_id: str,
    body:     ValidationPatch,
    request:  Request,
    user:     CurrentUser = Depends(require_role("supervisor")),
):
    """Actualiza el estado de validación (confirmed/false_positive) de una alerta. Requiere rol supervisor o superior."""
    if body.status not in ("confirmed", "false_positive"):
        raise HTTPException(status_code=422, detail="Invalid validation status")

    async with request.app.state.db_session() as session:
        result = await session.execute(
            text("""
                UPDATE alerts
                SET validation_status = :status,
                    validated_by = :user,
                    validated_at = NOW()
                WHERE id = :id
                RETURNING *
            """),
            {"status": body.status, "user": user.username, "id": alert_id},
        )
        row = result.mappings().fetchone()
        await session.commit()

    if not row:
        raise HTTPException(status_code=404, detail="Alert not found")
    return _row_to_alert(row)


# ── Helpers ───────────────────────────────────────────────────────
def _row_to_alert(row) -> AlertOut:
    related = row["related_cameras"]
    if isinstance(related, str):
        import json
        related = json.loads(related)
    return AlertOut(
        id=str(row["id"]),
        camera_id=row["camera_id"],
        camera_name=row["camera_name"],
        location=row["location"],
        crime_type=row["crime_type"],
        severity=row["severity"],
        confidence=float(row["confidence"]),
        timestamp=row["timestamp"].isoformat() if hasattr(row["timestamp"], "isoformat") else str(row["timestamp"]),
        thumbnail_url=row.get("thumbnail_url"),
        clip_url=row.get("clip_url"),
        pa_triggered=bool(row["pa_triggered"]),
        related_cameras=related or [],
        validation_status=row.get("validation_status", "pending"),
        validated_by=row.get("validated_by"),
        validated_at=row["validated_at"].isoformat() if row.get("validated_at") else None,
    )
