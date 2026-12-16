"""Tests for core/anomalies.py detectors, cross-investigation links, and edge cases."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.anomalies import (
    INDICATOR_DISCLAIMER,
    build_shared_entity_report,
    detect_anomalies,
    find_cross_investigation_links,
    mark_anomaly_reviewed,
)
from core.audit import list_events
from core.db import get_conn, init_db
from core.entities import extract_entities_and_relationships, make_entity_id, upsert_entity
from core.ingestion import ingest_file
from core.projects import create_project
from core.relationships import upsert_relationship

SAMPLE_DIR = Path("sample_data")


@pytest.fixture()
def anom_env(tmp_path):
    """Project loaded with all 6 sample_data files."""
    db_path = tmp_path / "anom_test.db"
    uploads_dir = tmp_path / "uploads"
    init_db(db_path)

    proj = create_project("Anomaly Case", db_path=db_path)
    pid = proj["project_id"]
    for fname in ("people.csv", "accounts.csv", "transactions.csv", "phones.json", "devices.json", "complaints.json"):
        ingest_file(pid, (SAMPLE_DIR / fname).read_bytes(), fname, db_path=db_path, uploads_dir=uploads_dir)
    extract_entities_and_relationships(pid, db_path=db_path)
    return {"db_path": db_path, "project_id": pid}


def test_both_planted_anomalies_detected_with_reason_and_disclaimer(anom_env):
    """Both TXN-901 huge amount and TXN-910..916 repeat burst are detected with explanations."""
    pid = anom_env["project_id"]
    db_path = anom_env["db_path"]

    results = detect_anomalies(pid, analyst_label="alice", db_path=db_path)
    assert len(results) >= 2

    for r in results:
        assert r["disclaimer"] == INDICATOR_DISCLAIMER
        assert r["category"] in {"transaction", "behavioural", "temporal", "network"}
        assert len(r["reason"]) > 10
        assert 0.0 <= r["severity"] <= 100.0
        assert isinstance(r["measurements"], dict)
        assert isinstance(r["supporting_source_record_ids"], list)

    huge = [r for r in results if r["category"] == "transaction" and "TXN-901" in r["transaction_id"]]
    assert len(huge) >= 1
    assert "4,850,000" in huge[0]["reason"]
    assert len(huge[0]["supporting_source_record_ids"]) >= 1

    repeat = [
        r for r in results
        if r["category"] == "transaction" and "50,000" in r["reason"] and "round-amount" in r["reason"]
    ]
    assert len(repeat) == 1
    assert repeat[0]["measurements"]["count"] == 7
    assert len(repeat[0]["supporting_source_record_ids"]) == 7

    # Analytical run logged in audit_events.
    runs = list_events(project_id=pid, event_type="anomaly_detection_run", db_path=db_path)
    assert len(runs) == 1


def test_shared_entity_found_across_two_investigations(anom_env):
    """Planted shared entity PER-007 (Vikram Nair) is found in both INV-TAG-RETAIL and INV-TAG-SHELL."""
    pid = anom_env["project_id"]
    db_path = anom_env["db_path"]

    per007 = make_entity_id("Person", "PER-007")
    info = find_cross_investigation_links(per007, project_id=pid, db_path=db_path)
    assert info["found"] is True
    assert info["is_shared"] is True
    assert "INV-TAG-RETAIL" in info["investigations"]
    assert "INV-TAG-SHELL" in info["investigations"]

    report = build_shared_entity_report(pid, db_path=db_path)
    shared_ids = {item["entity_id"] for item in report}
    assert per007 in shared_ids


def test_mark_reviewed_does_not_create_verified_finding(anom_env):
    """Marking an anomaly as reviewed records an audit event and inserts zero findings."""
    pid = anom_env["project_id"]
    db_path = anom_env["db_path"]

    results = detect_anomalies(pid, log_audit=False, db_path=db_path)
    target_id = results[0]["anomaly_id"]

    mark_anomaly_reviewed(pid, target_id, analyst_label="bob", note="Checked invoice", db_path=db_path)
    refreshed = detect_anomalies(pid, log_audit=False, db_path=db_path)
    match = next(r for r in refreshed if r["anomaly_id"] == target_id)
    assert match["reviewed"] is True

    with get_conn(db_path) as conn:
        findings_count = conn.execute("SELECT COUNT(*) FROM findings WHERE project_id = ?", (pid,)).fetchone()[0]
    assert findings_count == 0


def test_no_crash_on_empty_or_tiny_data(tmp_path):
    """Empty and 2-row datasets run cleanly without exceptions."""
    db_path = tmp_path / "tiny.db"
    init_db(db_path)
    empty_proj = create_project("Empty", db_path=db_path)
    assert detect_anomalies(empty_proj["project_id"], db_path=db_path) == []
    assert build_shared_entity_report(empty_proj["project_id"], db_path=db_path) == []

    tiny_proj = create_project("Tiny", db_path=db_path)
    pid = tiny_proj["project_id"]
    a1 = upsert_entity(pid, "Account", "A1", "A1", db_path=db_path)
    a2 = upsert_entity(pid, "Account", "A2", "A2", db_path=db_path)
    upsert_relationship(
        pid, a1, a2, "transferred_to",
        event_timestamp="2026-10-01T00:00:00Z",
        attributes={"transaction_id": "T1", "amount": 100.0},
        db_path=db_path,
    )
    res = detect_anomalies(pid, db_path=db_path)
    assert isinstance(res, list)
