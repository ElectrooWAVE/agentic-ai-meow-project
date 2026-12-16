"""Append-only audit logging for investigative actions and AI operations."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from core.db import get_conn, new_id, utc_now


def _serialize_details(details: Any) -> str:
    """Convert event details to a JSON string safely without failing on non-JSON types."""
    if details is None:
        return "{}"
    if isinstance(details, str):
        return json.dumps({"message": details})
    return json.dumps(details, default=str, ensure_ascii=False)


def log_event(
    project_id: str | None,
    investigation_id: str | None,
    event_type: str,
    entity_id: str | None = None,
    analyst_label: str = "analyst",
    details: Any = None,
    *,
    conn: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Record an audit event in ``audit_events``.

    Uses the caller's transaction if ``conn`` is supplied; otherwise opens its own
    connection to ``db_path``.
    """
    event_id = new_id("evt")
    created_at = utc_now()
    details_json = _serialize_details(details)
    label = (analyst_label or "analyst").strip() or "analyst"

    params = (
        event_id,
        project_id,
        investigation_id,
        event_type,
        entity_id,
        label,
        details_json,
        created_at,
    )
    sql = """
        INSERT INTO audit_events (
            event_id, project_id, investigation_id, event_type,
            entity_id, analyst_label, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """

    if conn is not None:
        conn.execute(sql, params)
    else:
        with get_conn(db_path) as own_conn:
            own_conn.execute(sql, params)

    return {
        "event_id": event_id,
        "project_id": project_id,
        "investigation_id": investigation_id,
        "event_type": event_type,
        "entity_id": entity_id,
        "analyst_label": label,
        "details_json": details_json,
        "created_at": created_at,
    }


def list_events(
    *,
    project_id: str | None = None,
    investigation_id: str | None = None,
    event_type: str | None = None,
    entity_id: str | None = None,
    analyst_label: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 500,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Query audit events with optional filters, newest first."""
    clauses: list[str] = []
    params: list[Any] = []

    if project_id:
        clauses.append("project_id = ?")
        params.append(project_id)
    if investigation_id:
        clauses.append("investigation_id = ?")
        params.append(investigation_id)
    if event_type:
        clauses.append("event_type = ?")
        params.append(event_type)
    if entity_id:
        clauses.append("entity_id = ?")
        params.append(entity_id)
    if analyst_label:
        clauses.append("analyst_label = ?")
        params.append(analyst_label)
    if date_from:
        clauses.append("created_at >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("created_at <= ?")
        params.append(date_to)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT event_id, project_id, investigation_id, event_type,
               entity_id, analyst_label, details_json, created_at
        FROM audit_events
        {where}
        ORDER BY rowid DESC
        LIMIT ?
    """
    params.append(limit)

    with get_conn(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]
