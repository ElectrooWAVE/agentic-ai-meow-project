"""Tests for sample_data ground truth and core/ingestion.py transactional pipeline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.audit import list_events
from core.db import get_conn, init_db
from core.ingestion import (
    DuplicateFileError,
    IngestionError,
    UNMAPPED_OPTION,
    compute_sha256,
    ingest_file,
    list_imports,
    list_source_records,
)
from core.projects import create_project

SAMPLE_DIR = Path("sample_data")


@pytest.fixture()
def env(tmp_path):
    """Provide an isolated DB, uploads dir, and project per test."""
    db_path = tmp_path / "ingest_test.db"
    uploads_dir = tmp_path / "uploads"
    init_db(db_path)
    proj = create_project("Ingestion Case", db_path=db_path)
    return {"db_path": db_path, "uploads_dir": uploads_dir, "project_id": proj["project_id"]}


def _row_counts(db_path: Path) -> dict[str, int]:
    with get_conn(db_path) as conn:
        return {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("source_files", "source_records", "audit_events")
        }


def test_csv_and_json_import_with_provenance_and_unmapped_fields(env):
    """Both CSV and JSON sample files import with complete provenance and preserved unmapped fields."""
    csv_bytes = (SAMPLE_DIR / "people.csv").read_bytes()
    json_bytes = (SAMPLE_DIR / "complaints.json").read_bytes()

    csv_res = ingest_file(
        env["project_id"],
        csv_bytes,
        "people.csv",
        mapping={"person_id": "person_id", "person_name": "person_name", "notes_raw": UNMAPPED_OPTION},
        source_system="kyc_export",
        analyst_label="alice",
        db_path=env["db_path"],
        uploads_dir=env["uploads_dir"],
    )
    json_res = ingest_file(
        env["project_id"],
        json_bytes,
        "complaints.json",
        analyst_label="bob",
        db_path=env["db_path"],
        uploads_dir=env["uploads_dir"],
    )

    assert csv_res["row_count"] == 10
    assert json_res["row_count"] == 4
    assert Path(csv_res["stored_path"]).is_file()
    assert Path(json_res["stored_path"]).is_file()

    # Every source record has filename, row_ref, sha256, import_timestamp, analyst_label, information_class.
    csv_records = list_source_records(source_file_id=csv_res["source_file_id"], db_path=env["db_path"])
    assert len(csv_records) == 10
    expected_csv_hash = compute_sha256(csv_bytes)
    for idx, rec in enumerate(csv_records, start=1):
        assert rec["filename"] == "people.csv"
        assert rec["row_ref"] == f"row:{idx}"
        assert rec["sha256"] == expected_csv_hash
        assert rec["import_timestamp"]
        assert rec["analyst_label"] == "alice"
        assert rec["information_class"] == "source_evidence"
        raw = json.loads(rec["raw_json"])
        assert "notes_raw" in raw  # unmapped field preserved verbatim!
        assert "notes_raw" in raw["_meow_mapping"]["unmapped_columns"]

    json_records = list_source_records(source_file_id=json_res["source_file_id"], db_path=env["db_path"])
    assert len(json_records) == 4
    expected_json_hash = compute_sha256(json_bytes)
    for idx, rec in enumerate(json_records, start=1):
        assert rec["filename"] == "complaints.json"
        assert rec["row_ref"] == f"item:{idx}"
        assert rec["sha256"] == expected_json_hash
        assert rec["analyst_label"] == "bob"

    history = list_imports(env["project_id"], db_path=env["db_path"])
    assert {h["filename"] for h in history} == {"people.csv", "complaints.json"}

    events = list_events(project_id=env["project_id"], event_type="data_imported", db_path=env["db_path"])
    assert len(events) == 2


def test_malformed_files_give_readable_errors(env):
    """Malformed JSON, malformed CSV, empty file, and unsupported extension raise readable IngestionError."""
    before = _row_counts(env["db_path"])

    with pytest.raises(IngestionError, match="Malformed JSON"):
        ingest_file(env["project_id"], b"{bad json", "broken.json", db_path=env["db_path"], uploads_dir=env["uploads_dir"])

    with pytest.raises(IngestionError, match="Malformed CSV"):
        ingest_file(
            env["project_id"],
            b"a,b\n1,2,3\n",
            "broken.csv",
            db_path=env["db_path"],
            uploads_dir=env["uploads_dir"],
        )

    with pytest.raises(IngestionError, match="empty"):
        ingest_file(env["project_id"], b"", "empty.csv", db_path=env["db_path"], uploads_dir=env["uploads_dir"])

    with pytest.raises(IngestionError, match="Unsupported file format"):
        ingest_file(env["project_id"], b"hello", "notes.txt", db_path=env["db_path"], uploads_dir=env["uploads_dir"])

    assert _row_counts(env["db_path"]) == before


def test_duplicate_sha256_blocked(env):
    """Re-importing a file with identical content (SHA-256) is blocked even under a different name."""
    raw = (SAMPLE_DIR / "accounts.csv").read_bytes()
    ingest_file(env["project_id"], raw, "accounts.csv", db_path=env["db_path"], uploads_dir=env["uploads_dir"])
    after_first = _row_counts(env["db_path"])

    with pytest.raises(DuplicateFileError, match="Duplicate file blocked"):
        ingest_file(
            env["project_id"],
            raw,
            "accounts_copy.csv",
            db_path=env["db_path"],
            uploads_dir=env["uploads_dir"],
        )

    assert _row_counts(env["db_path"]) == after_first


def test_failed_import_rolls_back_db_and_leaves_counts_unchanged(env, monkeypatch):
    """If an error occurs mid-transaction (e.g. audit insert failure), all DB rows roll back."""
    before = _row_counts(env["db_path"])
    raw = (SAMPLE_DIR / "transactions.csv").read_bytes()

    def boom(*args, **kwargs):
        raise RuntimeError("Simulated mid-transaction failure")

    monkeypatch.setattr("core.ingestion.log_event", boom)

    with pytest.raises(RuntimeError, match="Simulated mid-transaction failure"):
        ingest_file(env["project_id"], raw, "transactions.csv", db_path=env["db_path"], uploads_dir=env["uploads_dir"])

    assert _row_counts(env["db_path"]) == before
    # Archived upload file should also have been cleaned up on rollback.
    project_upload_dir = env["uploads_dir"] / env["project_id"]
    if project_upload_dir.exists():
        assert list(project_upload_dir.iterdir()) == []


def test_validation_rejects_bad_amount_without_db_mutation(env):
    """Invalid numeric transaction_amount fails validation and leaves DB row counts unchanged."""
    before = _row_counts(env["db_path"])
    bad_csv = b"transaction_id,transaction_amount,timestamp\nT1,NOT_A_NUMBER,2026-10-01T00:00:00Z\n"

    with pytest.raises(IngestionError, match="invalid numeric amount"):
        ingest_file(env["project_id"], bad_csv, "bad_txn.csv", db_path=env["db_path"], uploads_dir=env["uploads_dir"])

    assert _row_counts(env["db_path"]) == before


def test_sample_data_ground_truth_consistency():
    """ground_truth.json is valid and accurately matches planted sample_data artifacts."""
    gt = json.loads((SAMPLE_DIR / "ground_truth.json").read_text(encoding="utf-8"))
    assert len(gt["duplicate_person_pairs"]) == 3
    assert len(gt["transaction_anomalies"]) == 2
    assert len(gt["cross_investigation_entities"]) >= 1
    assert any(p["hops"] == 3 for p in gt["known_paths"])

    people_text = (SAMPLE_DIR / "people.csv").read_text(encoding="utf-8")
    for pair in gt["duplicate_person_pairs"]:
        assert pair["entity_a"]["name"] in people_text
        assert pair["entity_b"]["name"] in people_text

    txns_text = (SAMPLE_DIR / "transactions.csv").read_text(encoding="utf-8")
    for anomaly in gt["transaction_anomalies"]:
        for tid in anomaly["transaction_ids"]:
            assert tid in txns_text
