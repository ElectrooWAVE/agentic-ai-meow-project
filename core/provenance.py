"""Source provenance tracking, analyst notes, finding promotion, and evidence viewer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.audit import log_event
from core.db import get_conn, new_id, utc_now


def get_source_record(
    source_record_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Fetch a single original source record by ID, with parsed raw JSON."""
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM source_records WHERE source_record_id = ?",
            (source_record_id,),
        ).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["raw"] = json.loads(data.get("raw_json") or "{}")
    return data


def _fetch_records_by_ids(
    record_ids: list[str],
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Fetch multiple source records preserving deduplicated order."""
    unique_ids = list(dict.fromkeys(rid for rid in record_ids if rid))
    if not unique_ids:
        return []
    placeholders = ",".join("?" for _ in unique_ids)
    with get_conn(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM source_records WHERE source_record_id IN ({placeholders})",
            unique_ids,
        ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["raw"] = json.loads(item.get("raw_json") or "{}")
        result.append(item)
    return result


def get_entity_provenance(
    entity_id: str,
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return all original source records referenced by an entity."""
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT source_record_id, attributes_json FROM entities WHERE entity_id = ?",
            (entity_id,),
        ).fetchone()
    if row is None:
        return []
    attrs = json.loads(row["attributes_json"] or "{}")
    ids = list(attrs.get("_source_record_ids", []))
    if row["source_record_id"]:
        ids.insert(0, row["source_record_id"])
    return _fetch_records_by_ids(ids, db_path=db_path)


def get_relationship_provenance(
    relationship_id: str,
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return all original source records supporting a relationship."""
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT source_record_id, attributes_json FROM relationships WHERE relationship_id = ?",
            (relationship_id,),
        ).fetchone()
    if row is None:
        return []
    attrs = json.loads(row["attributes_json"] or "{}")
    ids = list(attrs.get("supporting_source_record_ids", []))
    if row["source_record_id"]:
        ids.insert(0, row["source_record_id"])
    return _fetch_records_by_ids(ids, db_path=db_path)


def append_transformation(
    relationship_id: str,
    action: str,
    *,
    details: dict[str, Any] | None = None,
    analyst_label: str = "analyst",
    investigation_id: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Append a timestamped entry to a relationship's transformation history."""
    entry = {
        "action": action,
        "details": details or {},
        "analyst_label": analyst_label,
        "timestamp": utc_now(),
    }
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT project_id, transformation_history_json FROM relationships WHERE relationship_id = ?",
            (relationship_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Relationship not found: {relationship_id}")
        history = json.loads(row["transformation_history_json"] or "[]")
        history.append(entry)
        conn.execute(
            "UPDATE relationships SET transformation_history_json = ? WHERE relationship_id = ?",
            (json.dumps(history, ensure_ascii=False, default=str), relationship_id),
        )
        log_event(
            project_id=row["project_id"],
            investigation_id=investigation_id,
            event_type="relationship_transformed",
            entity_id=relationship_id,
            analyst_label=analyst_label,
            details=entry,
            conn=conn,
        )
    return history


def get_transformation_history(
    relationship_id: str,
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return the transformation history list for a relationship."""
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT transformation_history_json FROM relationships WHERE relationship_id = ?",
            (relationship_id,),
        ).fetchone()
    if row is None:
        return []
    return json.loads(row["transformation_history_json"] or "[]")


def add_analyst_note(
    project_id: str,
    investigation_id: str,
    content: str,
    *,
    entity_id: str | None = None,
    relationship_id: str | None = None,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Create an analyst note (always ``information_class='analyst_note'``, never auto-verified)."""
    cleaned = (content or "").strip()
    if not cleaned:
        raise ValueError("Note content cannot be empty.")
    note_id = new_id("note")
    created_at = utc_now()
    label = (analyst_label or "analyst").strip() or "analyst"

    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO analyst_notes (
                note_id, project_id, investigation_id, entity_id,
                relationship_id, analyst_label, content, information_class, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'analyst_note', ?)
            """,
            (note_id, project_id, investigation_id, entity_id, relationship_id, label, cleaned, created_at),
        )
        log_event(
            project_id=project_id,
            investigation_id=investigation_id,
            event_type="analyst_note_added",
            entity_id=entity_id or relationship_id,
            analyst_label=label,
            details={"note_id": note_id, "relationship_id": relationship_id},
            conn=conn,
        )

    return {
        "note_id": note_id,
        "project_id": project_id,
        "investigation_id": investigation_id,
        "entity_id": entity_id,
        "relationship_id": relationship_id,
        "analyst_label": label,
        "content": cleaned,
        "information_class": "analyst_note",
        "created_at": created_at,
    }


def list_analyst_notes(
    project_id: str,
    *,
    investigation_id: str | None = None,
    entity_id: str | None = None,
    relationship_id: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """List analyst notes with optional investigation, entity, or relationship filters."""
    clauses = ["project_id = ?"]
    params: list[Any] = [project_id]
    if investigation_id:
        clauses.append("investigation_id = ?")
        params.append(investigation_id)
    if entity_id:
        clauses.append("entity_id = ?")
        params.append(entity_id)
    if relationship_id:
        clauses.append("relationship_id = ?")
        params.append(relationship_id)

    sql = f"""
        SELECT * FROM analyst_notes
        WHERE {' AND '.join(clauses)}
        ORDER BY created_at DESC, rowid DESC
    """
    with get_conn(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def list_findings(
    project_id: str,
    *,
    investigation_id: str | None = None,
    information_class: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """List findings with parsed supporting ID lists."""
    clauses = ["project_id = ?"]
    params: list[Any] = [project_id]
    if investigation_id:
        clauses.append("investigation_id = ?")
        params.append(investigation_id)
    if information_class:
        clauses.append("information_class = ?")
        params.append(information_class)

    sql = f"""
        SELECT * FROM findings
        WHERE {' AND '.join(clauses)}
        ORDER BY created_at DESC, rowid DESC
    """
    with get_conn(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    result: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["supporting_entity_ids"] = json.loads(item.get("supporting_entity_ids_json") or "[]")
        item["supporting_relationship_ids"] = json.loads(item.get("supporting_relationship_ids_json") or "[]")
        item["source_record_ids"] = json.loads(item.get("source_record_ids_json") or "[]")
        result.append(item)
    return result


def promote_hypothesis_to_verified(
    finding_id: str,
    *,
    analyst_label: str = "analyst",
    supporting_entity_ids: list[str] | None = None,
    supporting_relationship_ids: list[str] | None = None,
    source_record_ids: list[str] | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Explicit analyst action promoting an AI Hypothesis to a Verified Finding.

    Requires at least one supporting entity, relationship, or source record ID.
    """
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM findings WHERE finding_id = ?", (finding_id,)).fetchone()
        if row is None:
            raise ValueError(f"Finding not found: {finding_id}")

        ent_ids = list(
            dict.fromkeys(
                supporting_entity_ids
                if supporting_entity_ids is not None
                else json.loads(row["supporting_entity_ids_json"] or "[]")
            )
        )
        rel_ids = list(
            dict.fromkeys(
                supporting_relationship_ids
                if supporting_relationship_ids is not None
                else json.loads(row["supporting_relationship_ids_json"] or "[]")
            )
        )
        sr_ids = list(
            dict.fromkeys(
                source_record_ids
                if source_record_ids is not None
                else json.loads(row["source_record_ids_json"] or "[]")
            )
        )

        if not (ent_ids or rel_ids or sr_ids):
            raise ValueError(
                "Cannot promote to Verified Finding without at least one supporting "
                "entity ID, relationship ID, or source record ID."
            )

        conn.execute(
            """
            UPDATE findings
            SET information_class = 'verified_finding',
                supporting_entity_ids_json = ?,
                supporting_relationship_ids_json = ?,
                source_record_ids_json = ?,
                analyst_label = ?
            WHERE finding_id = ?
            """,
            (
                json.dumps(ent_ids),
                json.dumps(rel_ids),
                json.dumps(sr_ids),
                analyst_label,
                finding_id,
            ),
        )
        log_event(
            project_id=row["project_id"],
            investigation_id=row["investigation_id"],
            event_type="finding_verified",
            entity_id=finding_id,
            analyst_label=analyst_label,
            details={
                "finding_id": finding_id,
                "supporting_entity_ids": ent_ids,
                "supporting_relationship_ids": rel_ids,
                "source_record_ids": sr_ids,
            },
            conn=conn,
        )

        updated = conn.execute("SELECT * FROM findings WHERE finding_id = ?", (finding_id,)).fetchone()
    item = dict(updated)
    item["supporting_entity_ids"] = ent_ids
    item["supporting_relationship_ids"] = rel_ids
    item["source_record_ids"] = sr_ids
    return item


def get_evidence_view(
    ref_type: str,
    ref_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Unified evidence viewer payload for any entity, relationship, finding, or source record."""
    if ref_type == "source_record":
        rec = get_source_record(ref_id, db_path=db_path)
        return {
            "ref_type": ref_type,
            "ref_id": ref_id,
            "found": rec is not None,
            "source_records": [rec] if rec else [],
            "transformation_history": [],
        }

    if ref_type == "entity":
        recs = get_entity_provenance(ref_id, db_path=db_path)
        return {
            "ref_type": ref_type,
            "ref_id": ref_id,
            "found": bool(recs),
            "source_records": recs,
            "transformation_history": [],
        }

    if ref_type == "relationship":
        recs = get_relationship_provenance(ref_id, db_path=db_path)
        hist = get_transformation_history(ref_id, db_path=db_path)
        return {
            "ref_type": ref_type,
            "ref_id": ref_id,
            "found": bool(recs) or bool(hist),
            "source_records": recs,
            "transformation_history": hist,
        }

    if ref_type == "finding":
        with get_conn(db_path) as conn:
            row = conn.execute(
                "SELECT source_record_ids_json FROM findings WHERE finding_id = ?",
                (ref_id,),
            ).fetchone()
        if row is None:
            return {"ref_type": ref_type, "ref_id": ref_id, "found": False, "source_records": [], "transformation_history": []}
        sr_ids = json.loads(row["source_record_ids_json"] or "[]")
        recs = _fetch_records_by_ids(sr_ids, db_path=db_path)
        return {
            "ref_type": ref_type,
            "ref_id": ref_id,
            "found": True,
            "source_records": recs,
            "transformation_history": [],
        }

    raise ValueError(f"Unsupported evidence ref_type: {ref_type}")
