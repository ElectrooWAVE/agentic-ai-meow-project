"""Comprehensive tests for core/staging.py persistent queue, validation, templates, and import."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from core.audit import list_events
from core.db import get_conn, init_db
from core.ingestion import ingest_file
from core.projects import create_project
from core.staging import (
    apply_mapping_template,
    clear_queue,
    get_pending_upload,
    import_all_valid,
    import_staged_upload,
    list_mapping_templates,
    list_pending_uploads,
    preview_staged_file,
    reconcile_staging,
    remove_staged_file,
    save_mapping_template,
    stage_files,
    update_mapping,
    validate_staged_file,
)

SAMPLE_DIR = Path("sample_data")


@pytest.fixture()
def stg_env(tmp_path):
    """Isolated DB, pending_uploads dir, uploads dir, and project."""
    db_path = tmp_path / "staging_test.db"
    pending_dir = tmp_path / "pending_uploads"
    uploads_dir = tmp_path / "uploads"
    init_db(db_path)
    proj = create_project("Staging Case", db_path=db_path)
    return {
        "db_path": db_path,
        "pending_dir": pending_dir,
        "uploads_dir": uploads_dir,
        "project_id": proj["project_id"],
    }


def test_staged_file_persists_across_restart_and_stored_on_disk(stg_env):
    """Staged bytes live on disk (not SQLite) and survive a simulated app restart."""
    pid = stg_env["project_id"]
    db_path = stg_env["db_path"]
    raw = (SAMPLE_DIR / "people.csv").read_bytes()

    res = stage_files(
        pid, [("people.csv", raw)],
        db_path=db_path, pending_dir=stg_env["pending_dir"],
    )
    assert len(res["staged"]) == 1
    uid = res["staged"][0]["upload_id"]
    disk_path = Path(res["staged"][0]["staging_path"])
    assert disk_path.is_file()
    assert disk_path.read_bytes() == raw
    # Disk filename uses upload_id, not user filename
    assert disk_path.name == f"{uid}.csv"

    # Simulate restart by re-initializing DB and reading with a fresh query
    init_db(db_path)
    queue = list_pending_uploads(pid, db_path=db_path)
    assert len(queue) == 1
    assert queue[0]["upload_id"] == uid
    assert queue[0]["status"] == "Validated"
    # Verify SQLite has no file-content BLOB column
    with get_conn(db_path) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(pending_uploads)").fetchall()}
    assert "file_bytes" not in cols and "content" not in cols


def test_dedupe_within_queue_and_against_imported_files(stg_env):
    """Duplicate SHA-256 is skipped with clear reasons for both queue and already-imported."""
    pid = stg_env["project_id"]
    db_path = stg_env["db_path"]
    raw_acc = (SAMPLE_DIR / "accounts.csv").read_bytes()

    # Import accounts.csv directly first
    ingest_file(pid, raw_acc, "accounts.csv", db_path=db_path, uploads_dir=stg_env["uploads_dir"])

    raw_people = (SAMPLE_DIR / "people.csv").read_bytes()
    res = stage_files(
        pid,
        [
            ("accounts_dup.csv", raw_acc),
            ("people.csv", raw_people),
            ("people_again.csv", raw_people),
        ],
        db_path=db_path,
        pending_dir=stg_env["pending_dir"],
    )
    assert len(res["staged"]) == 1
    assert res["staged"][0]["filename"] == "people.csv"

    reasons = {s["filename"]: s["reason"] for s in res["skipped"]}
    assert "already imported on" in reasons["accounts_dup.csv"]
    assert reasons["people_again.csv"] == "already in queue"


def test_remove_and_clear_delete_files_while_validation_and_failure_keep_them(stg_env):
    """Validation and failed imports keep staged files; Remove and Clear delete them."""
    pid = stg_env["project_id"]
    db_path = stg_env["db_path"]
    bad_csv = b"transaction_id,transaction_amount,timestamp\nT1,BAD_NUM,2026-10-01T00:00:00Z\n"
    ok_csv = (SAMPLE_DIR / "people.csv").read_bytes()

    res = stage_files(
        pid, [("bad.csv", bad_csv), ("people.csv", ok_csv)],
        db_path=db_path, pending_dir=stg_env["pending_dir"],
    )
    bad_item, ok_item = res["staged"]
    assert bad_item["status"] == "Failed"
    assert Path(bad_item["staging_path"]).is_file()

    # Re-validating or failing import never deletes the staged file
    validate_staged_file(bad_item["upload_id"], force=True, db_path=db_path)
    imp_res = import_staged_upload(bad_item["upload_id"], db_path=db_path, uploads_dir=stg_env["uploads_dir"])
    assert imp_res["outcome"] == "Failed"
    assert Path(bad_item["staging_path"]).is_file()

    # Remove deletes just bad_item
    assert remove_staged_file(bad_item["upload_id"], db_path=db_path) is True
    assert not Path(bad_item["staging_path"]).exists()
    assert get_pending_upload(bad_item["upload_id"], db_path=db_path) is None
    assert Path(ok_item["staging_path"]).is_file()

    # Clear removes remaining queue items
    removed = clear_queue(pid, db_path=db_path)
    assert removed == 1
    assert not Path(ok_item["staging_path"]).exists()
    assert list_pending_uploads(pid, db_path=db_path) == []

    evts = {e["event_type"] for e in list_events(project_id=pid, db_path=db_path)}
    assert {"files_staged", "file_removed", "queue_cleared", "import_failed"}.issubset(evts)


def test_mappings_are_independent_and_change_triggers_revalidation(stg_env):
    """Changing mapping on file A does not touch file B and triggers revalidation."""
    pid = stg_env["project_id"]
    db_path = stg_env["db_path"]

    csv_a = b"col_x,col_y\n100,2026-10-01T00:00:00Z\n"
    csv_b = b"col_x,col_y\nnot_a_number,2026-10-01T00:00:00Z\n"

    res = stage_files(
        pid, [("a.csv", csv_a), ("b.csv", csv_b)],
        db_path=db_path, pending_dir=stg_env["pending_dir"],
    )
    uid_a, uid_b = res["staged"][0]["upload_id"], res["staged"][1]["upload_id"]

    # Map col_x -> transaction_amount on B only: B becomes Failed, A remains Validated!
    val_b = update_mapping(uid_b, {"col_x": "transaction_amount", "col_y": "timestamp"}, db_path=db_path)
    assert val_b["valid"] is False
    assert get_pending_upload(uid_b, db_path=db_path)["status"] == "Failed"
    assert get_pending_upload(uid_a, db_path=db_path)["status"] == "Validated"

    # Mapping templates: save and apply only on explicit call
    tpl = save_mapping_template("Txn Template", "CSV", {"col_x": "transaction_amount"}, db_path=db_path)
    assert len(list_mapping_templates(file_type="CSV", columns=["col_x"], db_path=db_path)) == 1
    assert len(list_mapping_templates(file_type="CSV", columns=["unrelated"], db_path=db_path)) == 0
    val_a2 = apply_mapping_template(uid_a, tpl["template_id"], db_path=db_path)
    assert val_a2["valid"] is True


def test_one_bad_file_does_not_block_import_all_and_summary_is_accurate(stg_env):
    """Import All skips invalid/failed files and imports all valid ones in separate transactions."""
    pid = stg_env["project_id"]
    db_path = stg_env["db_path"]

    ok1 = (SAMPLE_DIR / "people.csv").read_bytes()
    ok2 = (SAMPLE_DIR / "accounts.csv").read_bytes()
    bad = b"{broken json"

    stage_files(
        pid, [("people.csv", ok1), ("broken.json", bad), ("accounts.csv", ok2)],
        db_path=db_path, pending_dir=stg_env["pending_dir"],
    )

    summary = import_all_valid(pid, db_path=db_path, uploads_dir=stg_env["uploads_dir"])
    by_name = {r["filename"]: r for r in summary}
    assert by_name["people.csv"]["outcome"] == "Imported"
    assert by_name["people.csv"]["records_imported"] == 10
    assert by_name["accounts.csv"]["outcome"] == "Imported"
    assert by_name["accounts.csv"]["records_imported"] == 7
    assert by_name["broken.json"]["outcome"] == "Skipped-invalid"

    # Only broken.json remains in the pending queue
    remaining = list_pending_uploads(pid, include_imported=False, db_path=db_path)
    assert [r["filename"] for r in remaining] == ["broken.json"]


def test_hash_mismatch_rejected_and_staged_file_deleted_only_after_archive_verify(stg_env, monkeypatch):
    """Tampered staged file fails SHA-256 check; archive failure preserves staged file."""
    pid = stg_env["project_id"]
    db_path = stg_env["db_path"]
    raw = (SAMPLE_DIR / "people.csv").read_bytes()

    res = stage_files(pid, [("people.csv", raw)], db_path=db_path, pending_dir=stg_env["pending_dir"])
    uid = res["staged"][0]["upload_id"]
    staged_path = Path(res["staged"][0]["staging_path"])

    # Tamper disk bytes -> rejected
    staged_path.write_bytes(raw + b"\nTAMPERED")
    tamper_res = import_staged_upload(uid, db_path=db_path, uploads_dir=stg_env["uploads_dir"])
    assert tamper_res["outcome"] == "Failed"
    assert "SHA-256 mismatch" in tamper_res["reason"]
    assert staged_path.is_file()

    # Restore original bytes and test archive verification failure
    staged_path.write_bytes(raw)
    with get_conn(db_path) as conn:
        conn.execute("UPDATE pending_uploads SET status = 'Validated', error_message = '' WHERE upload_id = ?", (uid,))

    orig_sha = __import__("core.staging", fromlist=["compute_file_sha256"]).compute_file_sha256
    calls = {"n": 0}

    def fake_sha(path):
        calls["n"] += 1
        if calls["n"] == 2:  # second check is the archive verification
            return "0" * 64
        return orig_sha(path)

    monkeypatch.setattr("core.staging.compute_file_sha256", fake_sha)
    arch_fail = import_staged_upload(uid, db_path=db_path, uploads_dir=stg_env["uploads_dir"])
    assert arch_fail["outcome"] == "Failed"
    assert "Archive verification failed" in arch_fail["reason"]
    assert staged_path.is_file()


def test_missing_staged_file_reconcile_and_orphan_logging(stg_env, caplog):
    """Reconcile marks missing staged files Failed and logs orphan files without deleting them."""
    pid = stg_env["project_id"]
    db_path = stg_env["db_path"]
    raw = (SAMPLE_DIR / "people.csv").read_bytes()

    res = stage_files(pid, [("people.csv", raw)], db_path=db_path, pending_dir=stg_env["pending_dir"])
    uid = res["staged"][0]["upload_id"]
    Path(res["staged"][0]["staging_path"]).unlink()

    orphan = stg_env["pending_dir"] / pid / "orphan_file.csv"
    orphan.write_text("a,b\n1,2\n", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        rec = reconcile_staging(pid, db_path=db_path, pending_dir=stg_env["pending_dir"])

    assert uid in rec["missing_upload_ids"]
    assert str(orphan) in rec["orphan_files"]
    assert orphan.is_file()  # Not deleted!
    assert get_pending_upload(uid, db_path=db_path)["status"] == "Failed"
    assert get_pending_upload(uid, db_path=db_path)["error_message"] == "staged file missing"
    assert preview_staged_file(uid, db_path=db_path)["error"] == "staged file missing"
