"""Acceptance test (Section 9) with all 6 sample_data files + 2 error_tests files."""

from __future__ import annotations

from pathlib import Path

from core.db import init_db
from core.ingestion import list_imports
from core.projects import create_project
from core.staging import import_all_valid, list_pending_uploads, reconcile_staging, stage_files

SAMPLE_DIR = Path("sample_data")

ALL_ACCEPTANCE_FILES = [
    SAMPLE_DIR / "people.csv",
    SAMPLE_DIR / "accounts.csv",
    SAMPLE_DIR / "transactions.csv",
    SAMPLE_DIR / "phones.json",
    SAMPLE_DIR / "devices.json",
    SAMPLE_DIR / "complaints.json",
    SAMPLE_DIR / "error_tests" / "malformed.json",
    SAMPLE_DIR / "error_tests" / "missing_values.csv",
]


def test_acceptance_eight_demo_files_restart_and_dedupe(tmp_path):
    """Upload all 8 files, simulate restart mid-way, Import All, and re-upload accounts.csv."""
    db_path = tmp_path / "accept.db"
    pending_dir = tmp_path / "pending_uploads"
    uploads_dir = tmp_path / "uploads"
    init_db(db_path)

    pid = create_project("Acceptance Demo", db_path=db_path)["project_id"]

    # 1. Stage all 8 files at once
    items = [(p.name, p.read_bytes()) for p in ALL_ACCEPTANCE_FILES]
    staged_res = stage_files(pid, items, db_path=db_path, pending_dir=pending_dir)
    assert len(staged_res["staged"]) == 8
    assert staged_res["skipped"] == []

    by_name = {r["filename"]: r for r in staged_res["staged"]}
    for ok_name in ("people.csv", "accounts.csv", "transactions.csv", "phones.json", "devices.json", "complaints.json"):
        assert by_name[ok_name]["status"] == "Validated"
    assert by_name["malformed.json"]["status"] == "Failed"
    assert "Malformed JSON" in by_name["malformed.json"]["error_message"]
    assert by_name["missing_values.csv"]["status"] == "Failed"
    assert "invalid" in by_name["missing_values.csv"]["error_message"].lower()

    # 2. Simulate app restart mid-way (re-init DB + reconcile)
    init_db(db_path)
    rec = reconcile_staging(pid, db_path=db_path, pending_dir=pending_dir)
    assert rec["missing_upload_ids"] == []
    assert len(list_pending_uploads(pid, db_path=db_path)) == 8

    # 3. Import All Valid Files -> imports 6, skips 2 with reasons
    summary = import_all_valid(pid, db_path=db_path, uploads_dir=uploads_dir)
    outcomes = {r["filename"]: r for r in summary}
    imported_count = sum(1 for r in summary if r["outcome"] == "Imported")
    skipped_count = sum(1 for r in summary if r["outcome"] == "Skipped-invalid")
    assert imported_count == 6
    assert skipped_count == 2
    assert outcomes["malformed.json"]["reason"]
    assert outcomes["missing_values.csv"]["reason"]
    assert len(list_imports(pid, db_path=db_path)) == 6

    # 4. Re-upload accounts.csv -> reported as already imported
    reupload = stage_files(
        pid, [("accounts.csv", (SAMPLE_DIR / "accounts.csv").read_bytes())],
        db_path=db_path, pending_dir=pending_dir,
    )
    assert reupload["staged"] == []
    assert len(reupload["skipped"]) == 1
    assert reupload["skipped"][0]["filename"] == "accounts.csv"
    assert "already imported on" in reupload["skipped"][0]["reason"]
