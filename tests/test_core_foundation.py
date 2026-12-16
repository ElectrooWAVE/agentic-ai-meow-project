"""Tests for database schema, projects, investigations, persistence, and audit logging."""

from __future__ import annotations

import json
import sqlite3
import time

import pytest

from core.audit import list_events, log_event
from core.db import connect, init_db
from core.investigations import (
    create_investigation,
    list_investigations,
    open_investigation,
    rename_investigation,
)
from core.projects import (
    create_project,
    get_project,
    list_projects,
    open_project,
    rename_project,
)

EXPECTED_TABLES = {
    "projects",
    "investigations",
    "source_files",
    "source_records",
    "entities",
    "relationships",
    "investigation_entity_merges",
    "analyst_notes",
    "ai_conversations",
    "ai_messages",
    "findings",
    "reports",
    "audit_events",
}


@pytest.fixture()
def db_path(tmp_path):
    """Provide an isolated initialized SQLite DB path per test."""
    path = tmp_path / "test_meow_meow.db"
    init_db(path)
    return path


def test_all_prd_tables_exist_with_wal_and_fk(db_path):
    """Schema contains all 13 PRD 9.3 tables, WAL mode, and foreign keys enabled."""
    conn = connect(db_path)
    try:
        journal = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';"
            ).fetchall()
        }
        merge_cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(investigation_entity_merges);").fetchall()
        }
    finally:
        conn.close()

    assert journal.lower() == "wal"
    assert fk == 1
    assert EXPECTED_TABLES.issubset(tables)
    assert {
        "merge_id",
        "investigation_id",
        "merged_entity_id",
        "member_entity_id",
        "status",
        "created_at",
    }.issubset(merge_cols)


def test_information_class_constraint(db_path):
    """Invalid information_class values are rejected by SQLite CHECK constraints."""
    proj = create_project("Constraint Test", db_path=db_path)
    inv = create_investigation(proj["project_id"], "Inv 1", db_path=db_path)

    conn = connect(db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO analyst_notes (
                    note_id, project_id, investigation_id, content, information_class, created_at
                ) VALUES ('n1', ?, ?, 'hello', 'invalid_class', '2026-01-01T00:00:00+00:00')
                """,
                (proj["project_id"], inv["investigation_id"]),
            )
    finally:
        conn.close()


def test_rename_project_preserves_created_at(db_path):
    """Renaming a project updates its name without altering created_at."""
    proj = create_project(db_path=db_path)
    original_created_at = proj["created_at"]
    time.sleep(1.05)

    renamed = rename_project(proj["project_id"], "Operation Whiskers", db_path=db_path)
    assert renamed["name"] == "Operation Whiskers"
    assert renamed["created_at"] == original_created_at

    reloaded = open_project(proj["project_id"], db_path=db_path)
    assert reloaded["name"] == "Operation Whiskers"
    assert reloaded["created_at"] == original_created_at


def test_rename_investigation_preserves_created_at(db_path):
    """Renaming an investigation updates its name without altering created_at."""
    proj = create_project("Alpha", db_path=db_path)
    inv = create_investigation(proj["project_id"], db_path=db_path)
    original_created_at = inv["created_at"]
    time.sleep(1.05)

    renamed = rename_investigation(inv["investigation_id"], "Wire Transfers", db_path=db_path)
    assert renamed["name"] == "Wire Transfers"
    assert renamed["created_at"] == original_created_at

    reloaded = open_investigation(inv["investigation_id"], db_path=db_path)
    assert reloaded["name"] == "Wire Transfers"
    assert reloaded["created_at"] == original_created_at


def test_multiple_investigations_per_project(db_path):
    """A project can contain multiple investigations isolated from other projects."""
    p1 = create_project("Project One", db_path=db_path)
    p2 = create_project("Project Two", db_path=db_path)

    i1 = create_investigation(p1["project_id"], "Inv A", db_path=db_path)
    i2 = create_investigation(p1["project_id"], "Inv B", db_path=db_path)
    i3 = create_investigation(p2["project_id"], "Inv C", db_path=db_path)

    p1_invs = list_investigations(p1["project_id"], db_path=db_path)
    p2_invs = list_investigations(p2["project_id"], db_path=db_path)

    assert {i["investigation_id"] for i in p1_invs} == {i1["investigation_id"], i2["investigation_id"]}
    assert {i["investigation_id"] for i in p2_invs} == {i3["investigation_id"]}


def test_persistence_across_db_reopen(tmp_path):
    """Projects, investigations, and audit events persist after closing and reopening DB."""
    path = tmp_path / "persist.db"
    init_db(path)

    proj = create_project("Persistent Case", db_path=path)
    inv = create_investigation(proj["project_id"], "Initial Lead", db_path=path)
    rename_project(proj["project_id"], "Persistent Case v2", db_path=path)
    rename_investigation(inv["investigation_id"], "Verified Lead", db_path=path)

    # Re-initialize on the same file to simulate a fresh application session.
    init_db(path)
    projects = list_projects(db_path=path)
    assert len(projects) == 1
    assert projects[0]["name"] == "Persistent Case v2"
    assert projects[0]["created_at"] == proj["created_at"]

    invs = list_investigations(proj["project_id"], db_path=path)
    assert len(invs) == 1
    assert invs[0]["name"] == "Verified Lead"
    assert invs[0]["created_at"] == inv["created_at"]

    assert get_project(proj["project_id"], db_path=path) is not None


def test_audit_events_recorded(db_path):
    """Create and rename actions emit audit events with expected metadata."""
    proj = create_project("Audit Case", analyst_label="alice", db_path=db_path)
    rename_project(proj["project_id"], "Audit Case Renamed", analyst_label="bob", db_path=db_path)
    inv = create_investigation(proj["project_id"], "Lead 1", analyst_label="alice", db_path=db_path)
    rename_investigation(inv["investigation_id"], "Lead 1B", analyst_label="carol", db_path=db_path)
    log_event(
        proj["project_id"],
        inv["investigation_id"],
        "custom_check",
        entity_id="ent_123",
        analyst_label="alice",
        details={"ok": True},
        db_path=db_path,
    )

    events = list_events(project_id=proj["project_id"], db_path=db_path)
    types = [e["event_type"] for e in events]
    assert "project_created" in types
    assert "project_renamed" in types
    assert "investigation_created" in types
    assert "investigation_renamed" in types
    assert "custom_check" in types

    rename_evt = next(e for e in events if e["event_type"] == "project_renamed")
    assert rename_evt["analyst_label"] == "bob"
    details = json.loads(rename_evt["details_json"])
    assert details["old_name"] == "Audit Case"
    assert details["new_name"] == "Audit Case Renamed"

    inv_events = list_events(investigation_id=inv["investigation_id"], db_path=db_path)
    assert {e["event_type"] for e in inv_events} == {
        "investigation_created",
        "investigation_renamed",
        "custom_check",
    }
