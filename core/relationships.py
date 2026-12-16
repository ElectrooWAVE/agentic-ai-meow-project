"""Relationship extraction, storage, idempotent upsert, and querying."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from core.db import get_conn, utc_now

VALID_CREATION_METHODS = ("imported", "inferred")
VALID_DIRECTIONS = ("directed", "undirected")


def make_relationship_id(
    source_entity_id: str,
    relationship_type: str,
    target_entity_id: str,
    *,
    event_timestamp: str | None = None,
    source_record_id: str | None = None,
) -> str:
    """Compute a deterministic relationship ID so re-imports are idempotent."""
    raw = (
        f"{source_entity_id}:{relationship_type.strip().lower()}:{target_entity_id}:"
        f"{event_timestamp or ''}:{source_record_id or ''}"
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def upsert_relationship(
    project_id: str,
    source_entity_id: str,
    target_entity_id: str,
    relationship_type: str,
    *,
    direction: str = "directed",
    event_timestamp: str | None = None,
    attributes: dict[str, Any] | None = None,
    source_record_id: str | None = None,
    filename: str = "",
    sha256: str = "",
    row_ref: str = "",
    import_timestamp: str | None = None,
    analyst_label: str = "analyst",
    creation_method: str = "imported",
    information_class: str | None = None,
    conn: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
) -> str:
    """Create or update a relationship with provenance and creation_method metadata."""
    if creation_method not in VALID_CREATION_METHODS:
        raise ValueError(f"creation_method must be one of {VALID_CREATION_METHODS}.")
    if direction not in VALID_DIRECTIONS:
        raise ValueError(f"direction must be one of {VALID_DIRECTIONS}.")

    info_class = information_class or (
        "source_evidence" if creation_method == "imported" else "ai_hypothesis"
    )
    rel_id = make_relationship_id(
        source_entity_id,
        relationship_type,
        target_entity_id,
        event_timestamp=event_timestamp,
        source_record_id=source_record_id,
    )
    now = utc_now()
    incoming_attrs = dict(attributes or {})

    def _run(c: sqlite3.Connection) -> None:
        existing = c.execute(
            "SELECT attributes_json, source_record_id, transformation_history_json FROM relationships WHERE relationship_id = ?",
            (rel_id,),
        ).fetchone()
        if existing is None:
            sr_ids = [source_record_id] if source_record_id else []
            incoming_attrs["supporting_source_record_ids"] = sr_ids
            history = [
                {
                    "action": "created",
                    "creation_method": creation_method,
                    "analyst_label": analyst_label,
                    "timestamp": now,
                    "source_record_id": source_record_id,
                }
            ]
            c.execute(
                """
                INSERT INTO relationships (
                    relationship_id, project_id, source_entity_id, target_entity_id,
                    relationship_type, direction, attributes_json, source_record_id,
                    filename, sha256, row_ref, import_timestamp, analyst_label,
                    creation_method, information_class, transformation_history_json,
                    event_timestamp, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rel_id,
                    project_id,
                    source_entity_id,
                    target_entity_id,
                    relationship_type.strip().lower(),
                    direction,
                    json.dumps(incoming_attrs, ensure_ascii=False, default=str),
                    source_record_id,
                    filename,
                    sha256,
                    row_ref,
                    import_timestamp or now,
                    analyst_label,
                    creation_method,
                    info_class,
                    json.dumps(history, ensure_ascii=False),
                    event_timestamp,
                    now,
                ),
            )
        else:
            existing_attrs = json.loads(existing["attributes_json"] or "{}")
            merged = dict(existing_attrs)
            for k, v in incoming_attrs.items():
                if v is not None and str(v).strip() != "":
                    merged[k] = v
            sr_ids = list(existing_attrs.get("supporting_source_record_ids", []))
            if existing["source_record_id"] and existing["source_record_id"] not in sr_ids:
                sr_ids.append(existing["source_record_id"])
            if source_record_id and source_record_id not in sr_ids:
                sr_ids.append(source_record_id)
            merged["supporting_source_record_ids"] = sr_ids

            c.execute(
                """
                UPDATE relationships
                SET attributes_json = ?,
                    source_record_id = COALESCE(source_record_id, ?)
                WHERE relationship_id = ?
                """,
                (
                    json.dumps(merged, ensure_ascii=False, default=str),
                    source_record_id,
                    rel_id,
                ),
            )

    if conn is not None:
        _run(conn)
    else:
        with get_conn(db_path) as own_conn:
            _run(own_conn)
    return rel_id


def get_relationship(
    relationship_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Fetch a single relationship by ID."""
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM relationships WHERE relationship_id = ?",
            (relationship_id,),
        ).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["attributes"] = json.loads(data.get("attributes_json") or "{}")
    data["transformation_history"] = json.loads(data.get("transformation_history_json") or "[]")
    return data


def list_relationships(
    project_id: str,
    *,
    entity_id: str | None = None,
    relationship_type: str | None = None,
    creation_method: str | None = None,
    limit: int = 1000,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """List relationships for a project with optional entity, type, and method filters."""
    clauses = ["r.project_id = ?"]
    params: list[Any] = [project_id]

    if entity_id:
        clauses.append("(r.source_entity_id = ? OR r.target_entity_id = ?)")
        params.extend([entity_id, entity_id])
    if relationship_type and relationship_type != "All":
        clauses.append("r.relationship_type = ?")
        params.append(relationship_type.strip().lower())
    if creation_method and creation_method != "All":
        clauses.append("r.creation_method = ?")
        params.append(creation_method)

    sql = f"""
        SELECT r.*,
               se.name AS source_name, se.entity_type AS source_type,
               te.name AS target_name, te.entity_type AS target_type
        FROM relationships r
        JOIN entities se ON se.entity_id = r.source_entity_id
        JOIN entities te ON te.entity_id = r.target_entity_id
        WHERE {' AND '.join(clauses)}
        ORDER BY r.relationship_type ASC, r.event_timestamp ASC, r.rowid ASC
        LIMIT ?
    """
    params.append(limit)
    with get_conn(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["attributes"] = json.loads(item.get("attributes_json") or "{}")
        item["transformation_history"] = json.loads(item.get("transformation_history_json") or "[]")
        results.append(item)
    return results


def count_relationships_by_type(
    project_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, int]:
    """Return relationship counts grouped by relationship_type for a project."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT relationship_type, COUNT(*) AS cnt
            FROM relationships
            WHERE project_id = ?
            GROUP BY relationship_type
            ORDER BY relationship_type ASC
            """,
            (project_id,),
        ).fetchall()
    return {row["relationship_type"]: int(row["cnt"]) for row in rows}
