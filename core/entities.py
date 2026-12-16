"""Entity extraction, deterministic IDs, upsert, normalization, and lookup."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from core.audit import log_event
from core.db import get_conn, utc_now


def normalize_key(value: str) -> str:
    """Normalize an attribute value for deterministic entity IDs and matching."""
    text = str(value or "").strip().lower()
    return re.sub(r"\s+", " ", text)


def make_entity_id(entity_type: str, key_value: str) -> str:
    """Compute deterministic entity ID: sha1(type + normalized key attribute)[:16]."""
    raw = f"{normalize_key(entity_type)}:{normalize_key(key_value)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def upsert_entity(
    project_id: str,
    entity_type: str,
    key_value: str,
    name: str,
    *,
    attributes: dict[str, Any] | None = None,
    source_record_id: str | None = None,
    filename: str = "",
    sha256: str = "",
    row_ref: str = "",
    import_timestamp: str | None = None,
    analyst_label: str = "analyst",
    information_class: str = "source_evidence",
    conn: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
) -> str:
    """Insert or update an entity deterministically without duplicating on re-import."""
    entity_id = make_entity_id(entity_type, key_value)
    norm_name = normalize_key(name or key_value)
    now = utc_now()
    incoming_attrs = dict(attributes or {})
    incoming_attrs.setdefault("key", str(key_value).strip())

    def _run(c: sqlite3.Connection) -> None:
        existing = c.execute(
            "SELECT name, attributes_json, source_record_id FROM entities WHERE entity_id = ?",
            (entity_id,),
        ).fetchone()
        if existing is None:
            sr_ids = [source_record_id] if source_record_id else []
            incoming_attrs["_source_record_ids"] = sr_ids
            c.execute(
                """
                INSERT INTO entities (
                    entity_id, project_id, entity_type, name, normalized_name,
                    attributes_json, source_record_id, filename, sha256, row_ref,
                    import_timestamp, analyst_label, information_class, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entity_id,
                    project_id,
                    entity_type,
                    (name or str(key_value)).strip(),
                    norm_name,
                    json.dumps(incoming_attrs, ensure_ascii=False, default=str),
                    source_record_id,
                    filename,
                    sha256,
                    row_ref,
                    import_timestamp or now,
                    analyst_label,
                    information_class,
                    now,
                ),
            )
        else:
            existing_attrs = json.loads(existing["attributes_json"] or "{}")
            merged = dict(existing_attrs)
            for k, v in incoming_attrs.items():
                if v is not None and str(v).strip() != "":
                    merged[k] = v
            sr_ids = list(existing_attrs.get("_source_record_ids", []))
            if existing["source_record_id"] and existing["source_record_id"] not in sr_ids:
                sr_ids.append(existing["source_record_id"])
            if source_record_id and source_record_id not in sr_ids:
                sr_ids.append(source_record_id)
            merged["_source_record_ids"] = sr_ids

            # Prefer non-key descriptive name when enriching a stub entity.
            best_name = existing["name"]
            if (best_name == str(key_value).strip() or not best_name) and name:
                best_name = name.strip()

            c.execute(
                """
                UPDATE entities
                SET name = ?, normalized_name = ?, attributes_json = ?,
                    source_record_id = COALESCE(source_record_id, ?)
                WHERE entity_id = ?
                """,
                (
                    best_name,
                    normalize_key(best_name),
                    json.dumps(merged, ensure_ascii=False, default=str),
                    source_record_id,
                    entity_id,
                ),
            )

    if conn is not None:
        _run(conn)
    else:
        with get_conn(db_path) as own_conn:
            _run(own_conn)
    return entity_id


def get_entity(
    entity_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Fetch one entity by its deterministic ID."""
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM entities WHERE entity_id = ?",
            (entity_id,),
        ).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["attributes"] = json.loads(data.get("attributes_json") or "{}")
    return data


def list_entities(
    project_id: str,
    *,
    entity_type: str | None = None,
    search: str | None = None,
    limit: int = 500,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """List entities for a project with optional type filter and text search."""
    clauses = ["project_id = ?"]
    params: list[Any] = [project_id]

    if entity_type and entity_type != "All":
        clauses.append("entity_type = ?")
        params.append(entity_type)
    if search and search.strip():
        needle = f"%{search.strip().lower()}%"
        clauses.append("(LOWER(name) LIKE ? OR LOWER(entity_id) LIKE ? OR LOWER(attributes_json) LIKE ?)")
        params.extend([needle, needle, needle])

    sql = f"""
        SELECT * FROM entities
        WHERE {' AND '.join(clauses)}
        ORDER BY entity_type ASC, name ASC
        LIMIT ?
    """
    params.append(limit)
    with get_conn(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["attributes"] = json.loads(item.get("attributes_json") or "{}")
        result.append(item)
    return result


def count_entities_by_type(
    project_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, int]:
    """Return entity counts grouped by entity_type for a project."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT entity_type, COUNT(*) AS cnt
            FROM entities
            WHERE project_id = ?
            GROUP BY entity_type
            ORDER BY entity_type ASC
            """,
            (project_id,),
        ).fetchall()
    return {row["entity_type"]: int(row["cnt"]) for row in rows}


def _clean_record_payload(raw_json: str) -> dict[str, Any]:
    """Parse source_records.raw_json and strip internal mapping wrapper key."""
    data = json.loads(raw_json or "{}")
    data.pop("_meow_mapping", None)
    return data


def _extract_single_record(
    conn: sqlite3.Connection,
    project_id: str,
    rec_row: sqlite3.Row,
    analyst_label: str,
) -> tuple[int, int]:
    """Extract entities and relationships from one source record row."""
    from core.relationships import upsert_relationship

    raw = _clean_record_payload(rec_row["raw_json"])
    sr_id = rec_row["source_record_id"]
    prov = {
        "source_record_id": sr_id,
        "filename": rec_row["filename"],
        "sha256": rec_row["sha256"],
        "row_ref": rec_row["row_ref"],
        "import_timestamp": rec_row["import_timestamp"],
        "analyst_label": analyst_label,
    }
    case_ref = str(raw.get("case_ref") or "").strip()
    ent_count = 0
    rel_count = 0

    def _ent(e_type: str, key: str, name: str, attrs: dict[str, Any] | None = None) -> str:
        nonlocal ent_count
        extra = dict(attrs or {})
        if case_ref:
            extra.setdefault("case_ref", case_ref)
        eid = upsert_entity(
            project_id,
            e_type,
            key,
            name,
            attributes=extra,
            conn=conn,
            **prov,
        )
        ent_count += 1
        return eid

    def _rel(
        src_id: str,
        tgt_id: str,
        rel_type: str,
        *,
        direction: str = "directed",
        event_timestamp: str | None = None,
        attrs: dict[str, Any] | None = None,
    ) -> str:
        nonlocal rel_count
        rid = upsert_relationship(
            project_id,
            src_id,
            tgt_id,
            rel_type,
            direction=direction,
            event_timestamp=event_timestamp,
            attributes=attrs,
            creation_method="imported",
            conn=conn,
            **prov,
        )
        rel_count += 1
        return rid

    # 1. People records (e.g. people.csv)
    if raw.get("person_id") and raw.get("person_name"):
        pid = _ent(
            "Person",
            str(raw["person_id"]),
            str(raw["person_name"]),
            {
                "person_id": raw.get("person_id"),
                "email": raw.get("email"),
                "phone": raw.get("phone"),
                "city": raw.get("city") or raw.get("location"),
                "notes_raw": raw.get("notes_raw"),
            },
        )
        if raw.get("phone"):
            ph_id = _ent("Phone", str(raw["phone"]), str(raw["phone"]), {"phone": raw.get("phone")})
            _rel(pid, ph_id, "associated_with")

    # 2. Account records (e.g. accounts.csv)
    if raw.get("account_no") and not raw.get("complaint_id"):
        aid = _ent(
            "Account",
            str(raw["account_no"]),
            str(raw["account_no"]),
            {
                "account_no": raw.get("account_no"),
                "bank_name": raw.get("bank_name"),
                "account_type": raw.get("account_type"),
                "owner_person_id": raw.get("owner_person_id"),
            },
        )
        if raw.get("owner_person_id"):
            owner_id = _ent(
                "Person",
                str(raw["owner_person_id"]),
                str(raw.get("owner_name") or raw["owner_person_id"]),
                {"person_id": raw.get("owner_person_id")},
            )
            _rel(owner_id, aid, "owns")

    # 3. Transaction records (e.g. transactions.csv)
    if raw.get("transaction_id") and raw.get("source_account") and raw.get("target_account"):
        src_acc = _ent("Account", str(raw["source_account"]), str(raw["source_account"]), {"account_no": raw.get("source_account")})
        tgt_acc = _ent("Account", str(raw["target_account"]), str(raw["target_account"]), {"account_no": raw.get("target_account")})
        amount = raw.get("transaction_amount")
        try:
            amount_val: float | str = float(str(amount).replace(",", ""))
        except (TypeError, ValueError):
            amount_val = str(amount or "")
        _rel(
            src_acc,
            tgt_acc,
            "transferred_to",
            event_timestamp=str(raw.get("timestamp") or "") or None,
            attrs={
                "transaction_id": raw.get("transaction_id"),
                "amount": amount_val,
                "channel": raw.get("channel"),
                "case_ref": case_ref,
            },
        )

    # 4. Phone records (e.g. phones.json)
    if raw.get("phone_id") and raw.get("phone"):
        ph_id = _ent(
            "Phone",
            str(raw["phone"]),
            str(raw["phone"]),
            {
                "phone_id": raw.get("phone_id"),
                "phone": raw.get("phone"),
                "carrier": raw.get("carrier"),
            },
        )
        if raw.get("owner_person_id"):
            owner_id = _ent(
                "Person",
                str(raw["owner_person_id"]),
                str(raw.get("owner_name") or raw["owner_person_id"]),
                {"person_id": raw.get("owner_person_id")},
            )
            _rel(owner_id, ph_id, "associated_with")

    # 5. Device records (e.g. devices.json)
    if raw.get("device_id"):
        dev_id = _ent(
            "Device",
            str(raw["device_id"]),
            str(raw["device_id"]),
            {
                "device_id": raw.get("device_id"),
                "device_label": raw.get("device_label"),
                "ip_address": raw.get("ip_address"),
            },
        )
        if raw.get("owner_person_id"):
            owner_id = _ent(
                "Person",
                str(raw["owner_person_id"]),
                str(raw["owner_person_id"]),
                {"person_id": raw.get("owner_person_id")},
            )
            _rel(owner_id, dev_id, "uses")
        if raw.get("ip_address"):
            ip_id = _ent(
                "IPAddress",
                str(raw["ip_address"]),
                str(raw["ip_address"]),
                {"ip_address": raw.get("ip_address")},
            )
            _rel(dev_id, ip_id, "connected_to")

    # 6. Complaint records (e.g. complaints.json)
    if raw.get("complaint_id"):
        cmp_id = _ent(
            "Complaint",
            str(raw["complaint_id"]),
            str(raw["complaint_id"]),
            {
                "complaint_id": raw.get("complaint_id"),
                "description": raw.get("description"),
                "timestamp": raw.get("timestamp"),
                "case_ref": case_ref,
            },
        )
        if raw.get("person_id"):
            person_id = _ent(
                "Person",
                str(raw["person_id"]),
                str(raw.get("person_name") or raw["person_id"]),
                {"person_id": raw.get("person_id")},
            )
            _rel(
                cmp_id,
                person_id,
                "associated_with",
                event_timestamp=str(raw.get("timestamp") or "") or None,
                attrs={"case_ref": case_ref},
            )
        if raw.get("account_no"):
            acc_id = _ent(
                "Account",
                str(raw["account_no"]),
                str(raw["account_no"]),
                {"account_no": raw.get("account_no")},
            )
            _rel(
                cmp_id,
                acc_id,
                "associated_with",
                event_timestamp=str(raw.get("timestamp") or "") or None,
                attrs={"case_ref": case_ref},
            )

    return ent_count, rel_count


def extract_entities_and_relationships(
    project_id: str,
    *,
    source_file_id: str | None = None,
    investigation_id: str | None = None,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> dict[str, int]:
    """Extract entities and relationships idempotently from imported source_records."""
    with get_conn(db_path) as conn:
        if source_file_id:
            rows = conn.execute(
                "SELECT * FROM source_records WHERE project_id = ? AND source_file_id = ? ORDER BY rowid ASC",
                (project_id, source_file_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM source_records WHERE project_id = ? ORDER BY rowid ASC",
                (project_id,),
            ).fetchall()

        processed_ent = 0
        processed_rel = 0
        for row in rows:
            ec, rc = _extract_single_record(conn, project_id, row, analyst_label)
            processed_ent += ec
            processed_rel += rc

        total_entities = conn.execute(
            "SELECT COUNT(*) FROM entities WHERE project_id = ?",
            (project_id,),
        ).fetchone()[0]
        total_relationships = conn.execute(
            "SELECT COUNT(*) FROM relationships WHERE project_id = ?",
            (project_id,),
        ).fetchone()[0]

        log_event(
            project_id=project_id,
            investigation_id=investigation_id,
            event_type="entities_extracted",
            entity_id=None,
            analyst_label=analyst_label,
            details={
                "source_file_id": source_file_id,
                "records_processed": len(rows),
                "total_entities": total_entities,
                "total_relationships": total_relationships,
            },
            conn=conn,
        )

    return {
        "records_processed": len(rows),
        "total_entities": int(total_entities),
        "total_relationships": int(total_relationships),
    }
