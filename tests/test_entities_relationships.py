"""Tests for deterministic entities, relationships, provenance, and sample_data wiring."""

from __future__ import annotations

from collections import deque
from pathlib import Path

import pytest

from core.db import get_conn, init_db
from core.entities import (
    count_entities_by_type,
    extract_entities_and_relationships,
    make_entity_id,
)
from core.ingestion import ingest_file
from core.projects import create_project
from core.provenance import (
    append_transformation,
    get_entity_provenance,
    get_relationship_provenance,
    get_transformation_history,
)
from core.relationships import (
    count_relationships_by_type,
    list_relationships,
    upsert_relationship,
)

SAMPLE_DIR = Path("sample_data")
SAMPLE_FILES = [
    "people.csv",
    "accounts.csv",
    "transactions.csv",
    "phones.json",
    "devices.json",
    "complaints.json",
]


@pytest.fixture()
def loaded_project(tmp_path):
    """Ingest all 6 sample_data files and extract entities and relationships."""
    db_path = tmp_path / "er_test.db"
    uploads_dir = tmp_path / "uploads"
    init_db(db_path)
    proj = create_project("Sample Intel Case", db_path=db_path)
    pid = proj["project_id"]

    for fname in SAMPLE_FILES:
        raw = (SAMPLE_DIR / fname).read_bytes()
        ingest_file(pid, raw, fname, db_path=db_path, uploads_dir=uploads_dir)

    summary = extract_entities_and_relationships(pid, analyst_label="alice", db_path=db_path)
    return {"db_path": db_path, "project_id": pid, "summary": summary}


def test_sample_data_creates_expected_entity_and_relationship_counts(loaded_project):
    """Sample datasets produce the exact expected entity and relationship counts by type."""
    pid = loaded_project["project_id"]
    db_path = loaded_project["db_path"]

    ent_counts = count_entities_by_type(pid, db_path=db_path)
    assert ent_counts == {
        "Person": 10,
        "Account": 7,
        "Phone": 8,      # 10 people share 2 phones (+91-90000-10001 and +91-90000-10005) -> 8 distinct
        "Device": 5,
        "IPAddress": 4,  # DEV-005 and DEV-006 share 192.0.2.50
        "Complaint": 4,
    }

    rel_counts = count_relationships_by_type(pid, db_path=db_path)
    assert rel_counts["owns"] == 7
    assert rel_counts["transferred_to"] == 15
    assert rel_counts["uses"] == 5
    assert rel_counts["connected_to"] == 5
    assert rel_counts["associated_with"] >= 18  # people->phones + phones.json + complaints->person/account


def test_known_three_hop_path_exists(loaded_project):
    """The planted 3-hop path PER-001 -> ACC-101 -> ACC-109 -> PER-009 exists in extracted graph."""
    pid = loaded_project["project_id"]
    db_path = loaded_project["db_path"]

    start = make_entity_id("Person", "PER-001")
    end = make_entity_id("Person", "PER-009")

    rels = list_relationships(pid, db_path=db_path)
    adj: dict[str, set[str]] = {}
    for r in rels:
        adj.setdefault(r["source_entity_id"], set()).add(r["target_entity_id"])
        adj.setdefault(r["target_entity_id"], set()).add(r["source_entity_id"])

    # BFS shortest path
    q = deque([(start, [start])])
    seen = {start}
    found = None
    while q:
        node, path = q.popleft()
        if node == end:
            found = path
            break
        for nxt in adj.get(node, ()):
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, path + [nxt]))

    assert found is not None
    assert len(found) - 1 == 3
    assert found == [
        make_entity_id("Person", "PER-001"),
        make_entity_id("Account", "ACC-101"),
        make_entity_id("Account", "ACC-109"),
        make_entity_id("Person", "PER-009"),
    ]


def test_reextraction_is_idempotent(loaded_project):
    """Running extraction again creates zero duplicate entities or relationships."""
    pid = loaded_project["project_id"]
    db_path = loaded_project["db_path"]

    before_ent = loaded_project["summary"]["total_entities"]
    before_rel = loaded_project["summary"]["total_relationships"]

    second = extract_entities_and_relationships(pid, analyst_label="alice", db_path=db_path)
    assert second["total_entities"] == before_ent
    assert second["total_relationships"] == before_rel


def test_every_relationship_points_to_real_source_record(loaded_project):
    """Every extracted relationship references an existing source_records row."""
    pid = loaded_project["project_id"]
    db_path = loaded_project["db_path"]

    rels = list_relationships(pid, db_path=db_path)
    assert len(rels) > 0

    with get_conn(db_path) as conn:
        valid_sr_ids = {
            row[0]
            for row in conn.execute(
                "SELECT source_record_id FROM source_records WHERE project_id = ?",
                (pid,),
            ).fetchall()
        }

    for r in rels:
        assert r["source_record_id"] in valid_sr_ids
        assert r["creation_method"] == "imported"
        assert r["information_class"] == "source_evidence"

    # Provenance helper returns actual original records.
    sample_rel = rels[0]
    prov = get_relationship_provenance(sample_rel["relationship_id"], db_path=db_path)
    assert len(prov) >= 1
    assert prov[0]["source_record_id"] == sample_rel["source_record_id"]

    ent_prov = get_entity_provenance(make_entity_id("Person", "PER-001"), db_path=db_path)
    assert len(ent_prov) >= 2  # referenced across people.csv, accounts.csv, phones.json, devices.json


def test_inferred_relationship_and_transformation_history(loaded_project):
    """Inferred relationships are distinguishable from imported ones and log transformations."""
    pid = loaded_project["project_id"]
    db_path = loaded_project["db_path"]

    rel_id = upsert_relationship(
        pid,
        make_entity_id("Person", "PER-001"),
        make_entity_id("Person", "PER-002"),
        "possible_duplicate",
        direction="undirected",
        creation_method="inferred",
        analyst_label="ai_agent",
        db_path=db_path,
    )

    inferred = list_relationships(pid, creation_method="inferred", db_path=db_path)
    assert len(inferred) == 1
    assert inferred[0]["relationship_id"] == rel_id
    assert inferred[0]["information_class"] == "ai_hypothesis"

    history = append_transformation(
        rel_id,
        "confidence_updated",
        details={"score": 0.91},
        analyst_label="alice",
        db_path=db_path,
    )
    assert len(history) == 2
    reloaded_history = get_transformation_history(rel_id, db_path=db_path)
    assert reloaded_history[-1]["action"] == "confidence_updated"
