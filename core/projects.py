"""Project creation, listing, retrieval, renaming, and opening."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.audit import log_event
from core.db import get_conn, new_id, utc_now


def _next_default_name(conn) -> str:
    """Compute a sequential default project name such as 'Project 1'."""
    count = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    return f"Project {count + 1}"


def create_project(
    name: str | None = None,
    description: str = "",
    *,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Create a new project with an immutable creation timestamp and log an audit event."""
    project_id = new_id("proj")
    created_at = utc_now()

    with get_conn(db_path) as conn:
        final_name = (name or "").strip() or _next_default_name(conn)
        conn.execute(
            """
            INSERT INTO projects (project_id, name, description, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (project_id, final_name, description.strip(), created_at),
        )
        log_event(
            project_id=project_id,
            investigation_id=None,
            event_type="project_created",
            entity_id=None,
            analyst_label=analyst_label,
            details={"name": final_name},
            conn=conn,
        )

    return {
        "project_id": project_id,
        "name": final_name,
        "description": description.strip(),
        "created_at": created_at,
    }


def list_projects(*, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    """Return all projects ordered by creation order."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT project_id, name, description, created_at
            FROM projects
            ORDER BY created_at DESC, rowid DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def get_project(
    project_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Fetch a single project by ID, or None if not found."""
    with get_conn(db_path) as conn:
        row = conn.execute(
            """
            SELECT project_id, name, description, created_at
            FROM projects
            WHERE project_id = ?
            """,
            (project_id,),
        ).fetchone()
    return dict(row) if row else None


def open_project(
    project_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Open a project by ID, raising ValueError if it does not exist."""
    project = get_project(project_id, db_path=db_path)
    if project is None:
        raise ValueError(f"Project not found: {project_id}")
    return project


def rename_project(
    project_id: str,
    new_name: str,
    *,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Rename a project without modifying its original ``created_at`` timestamp."""
    cleaned = (new_name or "").strip()
    if not cleaned:
        raise ValueError("Project name cannot be empty.")

    with get_conn(db_path) as conn:
        existing = conn.execute(
            "SELECT project_id, name, description, created_at FROM projects WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        if existing is None:
            raise ValueError(f"Project not found: {project_id}")

        old_name = existing["name"]
        conn.execute(
            "UPDATE projects SET name = ? WHERE project_id = ?",
            (cleaned, project_id),
        )
        log_event(
            project_id=project_id,
            investigation_id=None,
            event_type="project_renamed",
            entity_id=None,
            analyst_label=analyst_label,
            details={"old_name": old_name, "new_name": cleaned},
            conn=conn,
        )
        updated = conn.execute(
            "SELECT project_id, name, description, created_at FROM projects WHERE project_id = ?",
            (project_id,),
        ).fetchone()
    return dict(updated)
