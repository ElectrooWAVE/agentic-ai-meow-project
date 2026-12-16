"""Investigation workspace management scoped to a project."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.audit import log_event
from core.db import get_conn, new_id, utc_now


def _next_default_name(conn, project_id: str) -> str:
    """Compute a sequential default investigation name within a project."""
    count = conn.execute(
        "SELECT COUNT(*) FROM investigations WHERE project_id = ?",
        (project_id,),
    ).fetchone()[0]
    return f"Investigation {count + 1}"


def create_investigation(
    project_id: str,
    name: str | None = None,
    description: str = "",
    *,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Create a new investigation inside a project and log an audit event."""
    investigation_id = new_id("inv")
    created_at = utc_now()

    with get_conn(db_path) as conn:
        project_exists = conn.execute(
            "SELECT 1 FROM projects WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        if project_exists is None:
            raise ValueError(f"Project not found: {project_id}")

        final_name = (name or "").strip() or _next_default_name(conn, project_id)
        conn.execute(
            """
            INSERT INTO investigations (investigation_id, project_id, name, description, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (investigation_id, project_id, final_name, description.strip(), created_at),
        )
        log_event(
            project_id=project_id,
            investigation_id=investigation_id,
            event_type="investigation_created",
            entity_id=None,
            analyst_label=analyst_label,
            details={"name": final_name},
            conn=conn,
        )

    return {
        "investigation_id": investigation_id,
        "project_id": project_id,
        "name": final_name,
        "description": description.strip(),
        "created_at": created_at,
    }


def list_investigations(
    project_id: str,
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return all investigations belonging to a project."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT investigation_id, project_id, name, description, created_at
            FROM investigations
            WHERE project_id = ?
            ORDER BY created_at DESC, rowid DESC
            """,
            (project_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_investigation(
    investigation_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Fetch a single investigation by ID, or None if not found."""
    with get_conn(db_path) as conn:
        row = conn.execute(
            """
            SELECT investigation_id, project_id, name, description, created_at
            FROM investigations
            WHERE investigation_id = ?
            """,
            (investigation_id,),
        ).fetchone()
    return dict(row) if row else None


def open_investigation(
    investigation_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Open an investigation by ID, raising ValueError if it does not exist."""
    investigation = get_investigation(investigation_id, db_path=db_path)
    if investigation is None:
        raise ValueError(f"Investigation not found: {investigation_id}")
    return investigation


def rename_investigation(
    investigation_id: str,
    new_name: str,
    *,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Rename an investigation without modifying its original ``created_at`` timestamp."""
    cleaned = (new_name or "").strip()
    if not cleaned:
        raise ValueError("Investigation name cannot be empty.")

    with get_conn(db_path) as conn:
        existing = conn.execute(
            """
            SELECT investigation_id, project_id, name, description, created_at
            FROM investigations
            WHERE investigation_id = ?
            """,
            (investigation_id,),
        ).fetchone()
        if existing is None:
            raise ValueError(f"Investigation not found: {investigation_id}")

        old_name = existing["name"]
        project_id = existing["project_id"]
        conn.execute(
            "UPDATE investigations SET name = ? WHERE investigation_id = ?",
            (cleaned, investigation_id),
        )
        log_event(
            project_id=project_id,
            investigation_id=investigation_id,
            event_type="investigation_renamed",
            entity_id=None,
            analyst_label=analyst_label,
            details={"old_name": old_name, "new_name": cleaned},
            conn=conn,
        )
        updated = conn.execute(
            """
            SELECT investigation_id, project_id, name, description, created_at
            FROM investigations
            WHERE investigation_id = ?
            """,
            (investigation_id,),
        ).fetchone()
    return dict(updated)
