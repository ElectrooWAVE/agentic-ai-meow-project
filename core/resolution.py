"""Entity resolution using RapidFuzz similarity, blocking, and investigation-scoped merges."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

from core.audit import log_event
from core.db import get_conn, new_id, utc_now


def _norm_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _norm_phone(value: Any) -> str:
    return re.sub(r"\D+", "", str(value or ""))


def _tokens(name: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", _norm_text(name)) if t]


def _pair_key(id_a: str, id_b: str) -> str:
    a, b = sorted((id_a, id_b))
    return f"rej:{a}:{b}"


def _blocking_keys(entity: dict[str, Any]) -> set[str]:
    """Generate blocking keys so comparisons stay inside same type and shared token/attr."""
    etype = entity["entity_type"]
    name_norm = _norm_text(entity.get("name"))
    toks = _tokens(name_norm)
    attrs = entity.get("attributes") or {}

    keys: set[str] = set()
    if toks:
        keys.add(f"{etype}|f:{toks[0][0]}")
        if len(toks) >= 2:
            keys.add(f"{etype}|l:{toks[-1]}")
    phone = _norm_phone(attrs.get("phone"))
    if len(phone) >= 7:
        keys.add(f"{etype}|ph:{phone}")
    email = _norm_text(attrs.get("email"))
    if email and "@" in email:
        keys.add(f"{etype}|em:{email}")
    return keys


def _score_pair(
    ent_a: dict[str, Any],
    ent_b: dict[str, Any],
) -> tuple[float, list[str], str]:
    """Score two candidate entities and return (score_0_100, matched_attrs, rationale)."""
    name_a = str(ent_a.get("name") or "")
    name_b = str(ent_b.get("name") or "")
    attrs_a = ent_a.get("attributes") or {}
    attrs_b = ent_b.get("attributes") or {}

    matched: list[str] = []
    reasons: list[str] = []

    fuzz_score = max(
        fuzz.token_sort_ratio(_norm_text(name_a), _norm_text(name_b)),
        fuzz.WRatio(_norm_text(name_a), _norm_text(name_b)),
    )
    score = fuzz_score * 0.60

    toks_a = _tokens(name_a)
    toks_b = _tokens(name_b)
    if (
        len(toks_a) >= 2
        and len(toks_b) >= 2
        and toks_a[-1] == toks_b[-1]
        and toks_a[0][0] == toks_b[0][0]
        and (len(toks_a[0]) == 1 or len(toks_b[0]) == 1)
    ):
        score += 22.0
        matched.append("name_initial_surname")
        reasons.append(f"name initial + surname match ('{name_a}' ~ '{name_b}', RapidFuzz {fuzz_score:.0f}%)")
    elif fuzz_score >= 80:
        matched.append("name")
        reasons.append(f"similar name ('{name_a}' ~ '{name_b}', RapidFuzz {fuzz_score:.0f}%)")

    phone_a = _norm_phone(attrs_a.get("phone"))
    phone_b = _norm_phone(attrs_b.get("phone"))
    if len(phone_a) >= 7 and phone_a == phone_b:
        score += 28.0
        matched.append("phone")
        reasons.append(f"matching phone ({attrs_a.get('phone')})")

    email_a = _norm_text(attrs_a.get("email"))
    email_b = _norm_text(attrs_b.get("email"))
    if email_a and email_a == email_b:
        score += 28.0
        matched.append("email")
        reasons.append(f"matching email ({attrs_a.get('email')})")

    city_a = _norm_text(attrs_a.get("city"))
    city_b = _norm_text(attrs_b.get("city"))
    if city_a and city_a == city_b:
        score += 6.0
        matched.append("city")
        reasons.append(f"same city ({attrs_a.get('city')})")

    for id_field in ("person_id", "account_no", "device_id", "complaint_id"):
        va = _norm_text(attrs_a.get(id_field))
        vb = _norm_text(attrs_b.get(id_field))
        if va and vb and va == vb:
            score += 25.0
            matched.append(id_field)
            reasons.append(f"matching {id_field} ({va})")

    final_score = round(min(score, 100.0), 1)
    rationale = "; ".join(reasons) if reasons else f"Name similarity {fuzz_score:.0f}%"
    return final_score, matched, rationale


def _get_investigation_project_id(conn, investigation_id: str) -> str:
    row = conn.execute(
        "SELECT project_id FROM investigations WHERE investigation_id = ?",
        (investigation_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Investigation not found: {investigation_id}")
    return str(row["project_id"])


def _load_project_entities(conn, project_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM entities WHERE project_id = ? ORDER BY entity_type ASC, name ASC",
        (project_id,),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["attributes"] = json.loads(item.get("attributes_json") or "{}")
        result.append(item)
    return result


def get_rejected_pairs(
    investigation_id: str,
    *,
    db_path: str | Path | None = None,
) -> set[str]:
    """Return canonical rejected pair keys remembered for an investigation."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT merged_entity_id
            FROM investigation_entity_merges
            WHERE investigation_id = ? AND status = 'rejected'
            """,
            (investigation_id,),
        ).fetchall()
    return {row["merged_entity_id"] for row in rows}


def find_duplicate_candidates(
    investigation_id: str,
    *,
    min_score: float = 60.0,
    entity_types: tuple[str, ...] | None = ("Person",),
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Detect candidate duplicate pairs using blocking + RapidFuzz + attribute matching.

    Excludes pairs already merged or rejected within ``investigation_id``.
    """
    with get_conn(db_path) as conn:
        project_id = _get_investigation_project_id(conn, investigation_id)
        entities = _load_project_entities(conn, project_id)
        active_members = {
            row["member_entity_id"]
            for row in conn.execute(
                """
                SELECT member_entity_id
                FROM investigation_entity_merges
                WHERE investigation_id = ? AND status = 'active'
                """,
                (investigation_id,),
            ).fetchall()
        }
        rejected_keys = {
            row["merged_entity_id"]
            for row in conn.execute(
                """
                SELECT merged_entity_id
                FROM investigation_entity_merges
                WHERE investigation_id = ? AND status = 'rejected'
                """,
                (investigation_id,),
            ).fetchall()
        }

    candidates_pool = [
        e
        for e in entities
        if e["entity_id"] not in active_members
        and (entity_types is None or e["entity_type"] in entity_types)
    ]

    blocks: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ent in candidates_pool:
        for bkey in _blocking_keys(ent):
            blocks[bkey].append(ent)

    seen_pairs: set[tuple[str, str]] = set()
    suggestions: list[dict[str, Any]] = []

    for group in blocks.values():
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                id_pair = tuple(sorted((a["entity_id"], b["entity_id"])))
                if id_pair in seen_pairs:
                    continue
                seen_pairs.add(id_pair)

                if _pair_key(a["entity_id"], b["entity_id"]) in rejected_keys:
                    continue

                score, matched, rationale = _score_pair(a, b)
                if score >= min_score:
                    suggestions.append(
                        {
                            "pair_key": _pair_key(a["entity_id"], b["entity_id"]),
                            "entity_type": a["entity_type"],
                            "entity_a": a,
                            "entity_b": b,
                            "score": score,
                            "matched_attributes": matched,
                            "rationale": rationale,
                        }
                    )

    suggestions.sort(key=lambda x: (-x["score"], x["entity_a"]["name"]))
    return suggestions


def merge_entities(
    investigation_id: str,
    member_entity_ids: list[str],
    display_name: str | None = None,
    *,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Merge two or more entities strictly inside ``investigation_id``.

    Never modifies or deletes original rows in ``entities`` or ``source_records``.
    """
    unique_members = list(dict.fromkeys(m for m in member_entity_ids if m))
    if len(unique_members) < 2:
        raise ValueError("At least two distinct entities are required to create a merge.")

    merged_entity_id = new_id("mrg")
    created_at = utc_now()

    with get_conn(db_path) as conn:
        project_id = _get_investigation_project_id(conn, investigation_id)
        placeholders = ",".join("?" for _ in unique_members)
        rows = conn.execute(
            f"SELECT entity_id, name, entity_type FROM entities WHERE project_id = ? AND entity_id IN ({placeholders})",
            [project_id, *unique_members],
        ).fetchall()
        if len(rows) != len(unique_members):
            raise ValueError("One or more member entities do not exist in this project.")

        longest_name = max((r["name"] for r in rows), key=len)
        final_display = (display_name or "").strip() or f"{longest_name} (merged)"
        if not final_display.endswith("(merged)"):
            final_display = f"{final_display} (merged)"

        for member_id in unique_members:
            conn.execute(
                """
                INSERT INTO investigation_entity_merges (
                    merge_id, investigation_id, merged_entity_id,
                    member_entity_id, display_name, status, analyst_label, created_at
                ) VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
                """,
                (
                    new_id("mgrow"),
                    investigation_id,
                    merged_entity_id,
                    member_id,
                    final_display,
                    analyst_label,
                    created_at,
                ),
            )

        log_event(
            project_id=project_id,
            investigation_id=investigation_id,
            event_type="entity_merged",
            entity_id=merged_entity_id,
            analyst_label=analyst_label,
            details={
                "merged_entity_id": merged_entity_id,
                "display_name": final_display,
                "member_entity_ids": unique_members,
            },
            conn=conn,
        )

    return {
        "merged_entity_id": merged_entity_id,
        "investigation_id": investigation_id,
        "display_name": final_display,
        "member_entity_ids": unique_members,
        "status": "active",
        "created_at": created_at,
    }


def unmerge_entities(
    investigation_id: str,
    merged_entity_id: str,
    *,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Reverse an active merge by setting status='reversed'. Deletes nothing."""
    with get_conn(db_path) as conn:
        project_id = _get_investigation_project_id(conn, investigation_id)
        rows = conn.execute(
            """
            SELECT member_entity_id, display_name
            FROM investigation_entity_merges
            WHERE investigation_id = ? AND merged_entity_id = ? AND status = 'active'
            """,
            (investigation_id, merged_entity_id),
        ).fetchall()
        if not rows:
            raise ValueError(f"Active merge not found: {merged_entity_id}")

        member_ids = [r["member_entity_id"] for r in rows]
        display_name = rows[0]["display_name"]
        conn.execute(
            """
            UPDATE investigation_entity_merges
            SET status = 'reversed'
            WHERE investigation_id = ? AND merged_entity_id = ? AND status = 'active'
            """,
            (investigation_id, merged_entity_id),
        )
        log_event(
            project_id=project_id,
            investigation_id=investigation_id,
            event_type="entity_unmerged",
            entity_id=merged_entity_id,
            analyst_label=analyst_label,
            details={
                "merged_entity_id": merged_entity_id,
                "display_name": display_name,
                "member_entity_ids": member_ids,
            },
            conn=conn,
        )

    return {
        "merged_entity_id": merged_entity_id,
        "investigation_id": investigation_id,
        "display_name": display_name,
        "member_entity_ids": member_ids,
        "status": "reversed",
    }


def reject_suggestion(
    investigation_id: str,
    entity_a_id: str,
    entity_b_id: str,
    *,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Remember a rejected duplicate suggestion strictly inside ``investigation_id``."""
    a, b = sorted((entity_a_id, entity_b_id))
    key = _pair_key(a, b)
    created_at = utc_now()

    with get_conn(db_path) as conn:
        project_id = _get_investigation_project_id(conn, investigation_id)
        existing = conn.execute(
            """
            SELECT merge_id FROM investigation_entity_merges
            WHERE investigation_id = ? AND merged_entity_id = ? AND status = 'rejected'
            """,
            (investigation_id, key),
        ).fetchone()
        if existing is None:
            conn.execute(
                """
                INSERT INTO investigation_entity_merges (
                    merge_id, investigation_id, merged_entity_id,
                    member_entity_id, display_name, status, analyst_label, created_at
                ) VALUES (?, ?, ?, ?, ?, 'rejected', ?, ?)
                """,
                (new_id("mgrej"), investigation_id, key, a, b, analyst_label, created_at),
            )
            log_event(
                project_id=project_id,
                investigation_id=investigation_id,
                event_type="merge_suggestion_rejected",
                entity_id=key,
                analyst_label=analyst_label,
                details={"entity_a_id": a, "entity_b_id": b},
                conn=conn,
            )

    return {
        "pair_key": key,
        "investigation_id": investigation_id,
        "entity_a_id": a,
        "entity_b_id": b,
        "status": "rejected",
    }


def list_active_merges(
    investigation_id: str,
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return grouped active merges for an investigation with member details and provenance."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT m.merged_entity_id, m.display_name, m.created_at, m.analyst_label,
                   e.entity_id, e.name, e.entity_type, e.source_record_id, e.attributes_json
            FROM investigation_entity_merges m
            JOIN entities e ON e.entity_id = m.member_entity_id
            WHERE m.investigation_id = ? AND m.status = 'active'
            ORDER BY m.created_at DESC, e.name ASC
            """,
            (investigation_id,),
        ).fetchall()

    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        mid = row["merged_entity_id"]
        attrs = json.loads(row["attributes_json"] or "{}")
        sr_ids = list(attrs.get("_source_record_ids", []))
        if row["source_record_id"] and row["source_record_id"] not in sr_ids:
            sr_ids.append(row["source_record_id"])

        if mid not in grouped:
            grouped[mid] = {
                "merged_entity_id": mid,
                "display_name": row["display_name"],
                "entity_type": row["entity_type"],
                "created_at": row["created_at"],
                "analyst_label": row["analyst_label"],
                "members": [],
                "member_entity_ids": [],
                "source_record_ids": [],
            }
        grouped[mid]["members"].append(
            {"entity_id": row["entity_id"], "name": row["name"], "entity_type": row["entity_type"]}
        )
        grouped[mid]["member_entity_ids"].append(row["entity_id"])
        for sid in sr_ids:
            if sid not in grouped[mid]["source_record_ids"]:
                grouped[mid]["source_record_ids"].append(sid)

    return list(grouped.values())


def get_effective_entities(
    investigation_id: str,
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Apply active member->merged mappings at read time for ``investigation_id`` only."""
    with get_conn(db_path) as conn:
        project_id = _get_investigation_project_id(conn, investigation_id)
        base_entities = _load_project_entities(conn, project_id)
        merge_rows = conn.execute(
            """
            SELECT merged_entity_id, member_entity_id, display_name, created_at
            FROM investigation_entity_merges
            WHERE investigation_id = ? AND status = 'active'
            """,
            (investigation_id,),
        ).fetchall()

    by_id = {e["entity_id"]: e for e in base_entities}
    member_to_merge: dict[str, str] = {}
    merge_groups: dict[str, dict[str, Any]] = {}

    for row in merge_rows:
        mid = row["merged_entity_id"]
        member_id = row["member_entity_id"]
        if member_id not in by_id:
            continue
        member_to_merge[member_id] = mid
        grp = merge_groups.setdefault(
            mid,
            {
                "display_name": row["display_name"],
                "created_at": row["created_at"],
                "members": [],
            },
        )
        grp["members"].append(by_id[member_id])

    effective: list[dict[str, Any]] = []
    for ent in base_entities:
        if ent["entity_id"] not in member_to_merge:
            item = dict(ent)
            item["is_merged"] = False
            item["member_entity_ids"] = [ent["entity_id"]]
            effective.append(item)

    for mid, grp in merge_groups.items():
        members = grp["members"]
        combined_attrs: dict[str, Any] = {}
        combined_sr_ids: list[str] = []
        for m in members:
            for k, v in (m.get("attributes") or {}).items():
                if k == "_source_record_ids":
                    for sid in v:
                        if sid not in combined_sr_ids:
                            combined_sr_ids.append(sid)
                elif k not in combined_attrs or not combined_attrs[k]:
                    combined_attrs[k] = v
            if m.get("source_record_id") and m["source_record_id"] not in combined_sr_ids:
                combined_sr_ids.append(m["source_record_id"])
        combined_attrs["_source_record_ids"] = combined_sr_ids

        effective.append(
            {
                "entity_id": mid,
                "project_id": project_id,
                "entity_type": members[0]["entity_type"],
                "name": grp["display_name"],
                "normalized_name": _norm_text(grp["display_name"]),
                "attributes": combined_attrs,
                "attributes_json": json.dumps(combined_attrs, ensure_ascii=False, default=str),
                "source_record_id": combined_sr_ids[0] if combined_sr_ids else None,
                "information_class": "source_evidence",
                "created_at": grp["created_at"],
                "is_merged": True,
                "member_entity_ids": [m["entity_id"] for m in members],
            }
        )

    effective.sort(key=lambda x: (x["entity_type"], x["name"]))
    return effective
