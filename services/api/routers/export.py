"""
services/api/routers/export.py
───────────────────────────────
Data export endpoints:
  GET /api/export/alerts/excel    — export filtered alerts to .xlsx
  GET /api/export/alerts/{id}/zip — export single alert with evidence as .zip
"""
from __future__ import annotations

import io
import json
import os
import zipfile
from datetime import datetime, timezone
from typing import Optional

import openpyxl
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from minio import Minio
from sqlalchemy import text

from routers.auth import CurrentUser, require_role

router = APIRouter()

MINIO_URL  = os.environ["MINIO_URL"].replace("http://", "").replace("https://", "")
MINIO_USER = os.environ["MINIO_USER"]
MINIO_PASS = os.environ["MINIO_PASSWORD"]

SEVERITY_LABELS = {
    "critical": "🔴 Crítica",
    "high":     "🔴 Alta",
    "medium":   "🟠 Media",
    "low":      "🟡 Baja",
}

CRIME_LABELS = {
    "armed_threat": "Amenaza armada",
    "robbery":      "Robo",
    "assault":      "Agresión",
    "vandalism":    "Vandalismo",
    "intrusion":    "Intrusión",
    "suspicious":   "Actividad sospechosa",
}


@router.get("/alerts/excel", summary="Exportar alertas a Excel")
async def export_alerts_excel(
    request:    Request,
    _user:      CurrentUser = Depends(require_role("operator")),
    camera_id:  Optional[str] = Query(None, description="Filtrar por cámara"),
    crime_type: Optional[list[str]] = Query(None, description="Filtrar por tipo de delito"),
    severity:   Optional[list[str]] = Query(None, description="Filtrar por severidad"),
    validation: Optional[list[str]] = Query(None, description="Filtrar por estado de validación"),
    date_from:  Optional[str] = Query(None, description="Fecha inicio (ISO 8601)"),
    date_to:    Optional[str] = Query(None, description="Fecha fin (ISO 8601)"),
    search:     Optional[str] = Query(None, description="Búsqueda por cámara o ubicación"),
):
    """Exporta alertas filtradas a archivo Excel (.xlsx) con información completa. Requiere rol operator o superior."""
    rows = await _fetch_alerts(request, camera_id, crime_type, severity, validation, date_from, date_to, search)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Alertas"

    # Header row
    headers = [
        "ID", "Cámara", "Ubicación", "Tipo de delito",
        "Severidad", "Confianza (%)", "Fecha/Hora",
        "Estado validación", "Validado por", "Perifoneo",
        "Cámaras relacionadas",
    ]
    ws.append(headers)
    for col_idx, _ in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = openpyxl.styles.Font(bold=True)

    # Data rows
    for row in rows:
        related = row["related_cameras"]
        if isinstance(related, str):
            related = json.loads(related)
        ts = row["timestamp"]
        ws.append([
            str(row["id"]),
            row["camera_name"],
            row["location"],
            CRIME_LABELS.get(row["crime_type"], row["crime_type"]),
            SEVERITY_LABELS.get(row["severity"], row["severity"]),
            round(float(row["confidence"]) * 100, 1),
            ts.isoformat() if hasattr(ts, "isoformat") else str(ts),
            row.get("validation_status", "pending"),
            row.get("validated_by") or "",
            "Sí" if row.get("pa_triggered") else "No",
            ", ".join(related) if related else "",
        ])

    # Auto-width columns
    for col in ws.columns:
        max_len = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 50)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    filename = f"alertas_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/alerts/{alert_id}/zip", summary="Exportar alerta como ZIP")
async def export_alert_zip(
    alert_id: str,
    request:  Request,
    _user:    CurrentUser = Depends(require_role("operator")),
):
    """Exporta una alerta con metadatos JSON y miniatura como archivo ZIP. Requiere rol operator o superior."""
    async with request.app.state.db_session() as session:
        row = (await session.execute(
            text("SELECT * FROM alerts WHERE id = :id"),
            {"id": alert_id},
        )).mappings().fetchone()

    if not row:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Alert not found")

    minio = Minio(MINIO_URL, access_key=MINIO_USER, secret_key=MINIO_PASS, secure=False)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        # Metadata JSON
        related = row["related_cameras"]
        if isinstance(related, str):
            related = json.loads(related)
        metadata = {
            "id":               str(row["id"]),
            "camera_id":        row["camera_id"],
            "camera_name":      row["camera_name"],
            "location":         row["location"],
            "crime_type":       row["crime_type"],
            "severity":         row["severity"],
            "confidence":       float(row["confidence"]),
            "timestamp":        str(row["timestamp"]),
            "pa_triggered":     bool(row["pa_triggered"]),
            "related_cameras":  related or [],
            "validation_status": row.get("validation_status"),
            "validated_by":     row.get("validated_by"),
            "exported_at":      datetime.now(timezone.utc).isoformat(),
        }
        zf.writestr("metadata.json", json.dumps(metadata, ensure_ascii=False, indent=2))

        # Thumbnail from MinIO
        if thumbnail_url := row.get("thumbnail_url"):
            try:
                parts = thumbnail_url.lstrip("/").split("/", 1)
                bucket, key = parts[0], parts[1]
                response = minio.get_object(bucket, key)
                zf.writestr(f"thumbnail.jpg", response.read())
                response.close()
            except Exception:
                pass  # Evidence may have been purged

    buf.seek(0)
    filename = f"alerta_{alert_id[:8]}_{datetime.now(timezone.utc).strftime('%Y%m%d')}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Helpers ───────────────────────────────────────────────────────
async def _fetch_alerts(request, camera_id, crime_type, severity, validation, date_from, date_to, search) -> list:
    conditions = ["1=1"]
    params: dict = {}

    if camera_id:
        conditions.append("(camera_id = :camera_id OR location ILIKE :cs OR camera_name ILIKE :cs)")
        params.update({"camera_id": camera_id, "cs": f"%{camera_id}%"})
    if crime_type:
        conditions.append("crime_type = ANY(:ct)")
        params["ct"] = crime_type
    if severity:
        conditions.append("severity = ANY(:sv)")
        params["sv"] = severity
    if validation:
        conditions.append("validation_status = ANY(:vs)")
        params["vs"] = validation
    if date_from:
        conditions.append("timestamp >= :df")
        params["df"] = date_from
    if date_to:
        conditions.append("timestamp <= :dt")
        params["dt"] = date_to
    if search:
        conditions.append("(camera_name ILIKE :s OR location ILIKE :s OR id::text ILIKE :s)")
        params["s"] = f"%{search}%"

    where = " AND ".join(conditions)
    async with request.app.state.db_session() as session:
        rows = (await session.execute(
            text(f"SELECT * FROM alerts WHERE {where} ORDER BY timestamp DESC LIMIT 5000"),
            params,
        )).mappings().all()
    return list(rows)
