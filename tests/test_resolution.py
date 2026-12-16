"""Critical tests for entity resolution, investigation isolation, and reversible merges."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.audit import list_events
from core.db import get_conn, init_db
from core.entities import extract_entities_and_relationships, make_entity_id
from core.ingestion import ingest_file
from core.investigations import create_investigation
from core.projects import create_project
from core.resolution import (
    find_duplicate_candidates,
    get_effective_entities,
    list_active_merges,
    merge_entities,
    reject_suggestion,
    unmerge_entities,
)

SAMPLE_DIR = Path("sample_data")


@pytest.fixture()
def res_env(tmp_path):
    """Set up a project with sample data and two separate investigations (A and B)."""
    db_path = tmp_path / "res_test.db"
    uploads_dir = tmp_path / "uploads"
    init_db(db_path)

    proj = create_project("Resolution Case", db_path=db_path)
    pid = proj["project_id"]
    for fname in ("people.csv", "accounts.csv", "transactions.csv", "phones.json", "devices.json", "complaints.json"):
        ingest_file(pid, (SAMPLE_DIR / fname).read_bytes(), fname, db_path=db_path, uploads_dir=uploads_dir)
    extract_entities_and_relationships(pid, db_path=db_path)

    inv_a = create_investigation(pid, "Investigation A", db_path=db_path)
    inv_b = create_investigation(pid, "Investigation B", db_path=db_path)
    return {
        "db_path": db_path,
        "project_id": pid,
        "inv_a": inv_a["investigation_id"],
        "inv_b": inv_b["investigation_id"],
    }


def _table_counts(db_path: Path) -> dict[str, int]:
    with get_conn(db_path) as conn:
        return {
            "entities": conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0],
            "source_records": conn.execute("SELECT COUNT(*) FROM source_records").fetchone()[0],
        }


def test_all_three_planted_duplicate_pairs_are_suggested(res_env):
    """All 3 planted duplicate person pairs from ground_truth.json appear in suggestions."""
    gt = json.loads((SAMPLE_DIR / "ground_truth.json").read_text(encoding="utf-8"))
    suggestions = find_duplicate_candidates(res_env["inv_a"], db_path=res_env["db_path"])
    found_pairs = {
        tuple(sorted((s["entity_a"]["entity_id"], s["entity_b"]["entity_id"])))
        for s in suggestions
    }

    for pair in gt["duplicate_person_pairs"]:
        id_a = make_entity_id("Person", pair["entity_a"]["person_id"])
        id_b = make_entity_id("Person", pair["entity_b"]["person_id"])
        assert tuple(sorted((id_a, id_b))) in found_pairs

    for s in suggestions:
        assert s["score"] >= 60.0
        assert len(s["rationale"]) > 0


def test_merge_in_investigation_a_does_not_affect_investigation_b(res_env):
    """Critical: merging R. Sharma & Rahul Sharma in Inv A leaves Inv B completely unchanged."""
    db_path = res_env["db_path"]
    inv_a = res_env["inv_a"]
    inv_b = res_env["inv_b"]
    before_counts = _table_counts(db_path)

    r_sharma = make_entity_id("Person", "PER-001")
    rahul_sharma = make_entity_id("Person", "PER-002")

    eff_b_before = get_effective_entities(inv_b, db_path=db_path)
    assert len(eff_b_before) == before_counts["entities"]

    merge = merge_entities(inv_a, [r_sharma, rahul_sharma], analyst_label="alice", db_path=db_path)
    assert merge["display_name"].endswith("(merged)")

    # Inv A shows 1 merged entity replacing the 2 members, with combined provenance.
    eff_a = get_effective_entities(inv_a, db_path=db_path)
    assert len(eff_a) == before_counts["entities"] - 1
    merged_ent = next(e for e in eff_a if e["entity_id"] == merge["merged_entity_id"])
    assert merged_ent["is_merged"] is True
    assert set(merged_ent["member_entity_ids"]) == {r_sharma, rahul_sharma}
    assert len(merged_ent["attributes"]["_source_record_ids"]) >= 2

    # Inv B is completely unchanged!
    eff_b_after = get_effective_entities(inv_b, db_path=db_path)
    assert len(eff_b_after) == before_counts["entities"]
    eff_b_ids = {e["entity_id"] for e in eff_b_after}
    assert r_sharma in eff_b_ids
    assert rahul_sharma in eff_b_ids
    assert merge["merged_entity_id"] not in eff_b_ids

    # Original DB tables untouched.
    assert _table_counts(db_path) == before_counts


def test_unmerge_sets_reversed_and_restores_originals_without_deleting(res_env):
    """Critical: unmerge marks status='reversed', deletes nothing, and restores originals."""
    db_path = res_env["db_path"]
    inv_a = res_env["inv_a"]
    before_counts = _table_counts(db_path)

    a = make_entity_id("Person", "PER-003")
    b = make_entity_id("Person", "PER-004")

    merge = merge_entities(inv_a, [a, b], analyst_label="bob", db_path=db_path)
    assert len(list_active_merges(inv_a, db_path=db_path)) == 1

    unmerge = unmerge_entities(inv_a, merge["merged_entity_id"], analyst_label="bob", db_path=db_path)
    assert unmerge["status"] == "reversed"
    assert list_active_merges(inv_a, db_path=db_path) == []

    # Verify rows still exist in DB with status='reversed' (nothing deleted!).
    with get_conn(db_path) as conn:
        statuses = {
            row[0]
            for row in conn.execute(
                "SELECT status FROM investigation_entity_merges WHERE merged_entity_id = ?",
                (merge["merged_entity_id"],),
            ).fetchall()
        }
    assert statuses == {"reversed"}

    eff_a = get_effective_entities(inv_a, db_path=db_path)
    eff_a_ids = {e["entity_id"] for e in eff_a}
    assert a in eff_a_ids and b in eff_a_ids
    assert merge["merged_entity_id"] not in eff_a_ids
    assert _table_counts(db_path) == before_counts

    # Audit events logged for both merge and unmerge.
    evts = [e["event_type"] for e in list_events(investigation_id=inv_a, db_path=db_path)]
    assert "entity_merged" in evts
    assert "entity_unmerged" in evts


def test_rejected_suggestions_are_remembered_per_investigation(res_env):
    """Rejecting a suggestion in Inv A hides it in Inv A but keeps it visible in Inv B."""
    db_path = res_env["db_path"]
    inv_a = res_env["inv_a"]
    inv_b = res_env["inv_b"]

    id_a = make_entity_id("Person", "PER-005")
    id_b = make_entity_id("Person", "PER-006")

    reject_suggestion(inv_a, id_a, id_b, analyst_label="carol", db_path=db_path)

    sugs_a = find_duplicate_candidates(inv_a, db_path=db_path)
    pairs_a = {tuple(sorted((s["entity_a"]["entity_id"], s["entity_b"]["entity_id"]))) for s in sugs_a}
    assert tuple(sorted((id_a, id_b))) not in pairs_a

    sugs_b = find_duplicate_candidates(inv_b, db_path=db_path)
    pairs_b = {tuple(sorted((s["entity_a"]["entity_id"], s["entity_b"]["entity_id"]))) for s in sugs_b}
    assert tuple(sorted((id_a, id_b))) in pairs_b
