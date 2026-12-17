"""SQLite (WAL mode) database connection, schema initialization, and helpers."""

from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from dotenv import load_dotenv

load_dotenv()

DEFAULT_DB_PATH = "data/meow_meow.db"

INFORMATION_CLASSES = (
    "source_evidence",
    "analyst_note",
    "ai_hypothesis",
    "verified_finding",
)

_INFO_CLASS_CHECK = (
    "CHECK (information_class IN ("
    "'source_evidence', 'analyst_note', 'ai_hypothesis', 'verified_finding'"
    "))"
)

SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS investigations (
    investigation_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS source_files (
    source_file_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    file_format TEXT NOT NULL,
    source_system TEXT DEFAULT '',
    sha256 TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    row_count INTEGER DEFAULT 0,
    import_timestamp TEXT NOT NULL,
    analyst_label TEXT DEFAULT 'analyst',
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS source_records (
    source_record_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    source_file_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    row_ref TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    import_timestamp TEXT NOT NULL,
    analyst_label TEXT DEFAULT 'analyst',
    information_class TEXT NOT NULL DEFAULT 'source_evidence' {_INFO_CLASS_CHECK},
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE,
    FOREIGN KEY (source_file_id) REFERENCES source_files (source_file_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS entities (
    entity_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    attributes_json TEXT DEFAULT '{{}}',
    source_record_id TEXT,
    filename TEXT DEFAULT '',
    sha256 TEXT DEFAULT '',
    row_ref TEXT DEFAULT '',
    import_timestamp TEXT,
    analyst_label TEXT DEFAULT 'analyst',
    information_class TEXT NOT NULL DEFAULT 'source_evidence' {_INFO_CLASS_CHECK},
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE,
    FOREIGN KEY (source_record_id) REFERENCES source_records (source_record_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS relationships (
    relationship_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    source_entity_id TEXT NOT NULL,
    target_entity_id TEXT NOT NULL,
    relationship_type TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'directed',
    attributes_json TEXT DEFAULT '{{}}',
    source_record_id TEXT,
    filename TEXT DEFAULT '',
    sha256 TEXT DEFAULT '',
    row_ref TEXT DEFAULT '',
    import_timestamp TEXT,
    analyst_label TEXT DEFAULT 'analyst',
    creation_method TEXT NOT NULL DEFAULT 'imported',
    information_class TEXT NOT NULL DEFAULT 'source_evidence' {_INFO_CLASS_CHECK},
    transformation_history_json TEXT DEFAULT '[]',
    event_timestamp TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE,
    FOREIGN KEY (source_entity_id) REFERENCES entities (entity_id) ON DELETE CASCADE,
    FOREIGN KEY (target_entity_id) REFERENCES entities (entity_id) ON DELETE CASCADE,
    FOREIGN KEY (source_record_id) REFERENCES source_records (source_record_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS investigation_entity_merges (
    merge_id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL,
    merged_entity_id TEXT NOT NULL,
    member_entity_id TEXT NOT NULL,
    display_name TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'reversed', 'unmerged', 'rejected')),
    analyst_label TEXT DEFAULT 'analyst',
    created_at TEXT NOT NULL,
    FOREIGN KEY (investigation_id) REFERENCES investigations (investigation_id) ON DELETE CASCADE,
    FOREIGN KEY (member_entity_id) REFERENCES entities (entity_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS analyst_notes (
    note_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    investigation_id TEXT NOT NULL,
    entity_id TEXT,
    relationship_id TEXT,
    analyst_label TEXT NOT NULL DEFAULT 'analyst',
    content TEXT NOT NULL,
    information_class TEXT NOT NULL DEFAULT 'analyst_note' {_INFO_CLASS_CHECK},
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE,
    FOREIGN KEY (investigation_id) REFERENCES investigations (investigation_id) ON DELETE CASCADE,
    FOREIGN KEY (entity_id) REFERENCES entities (entity_id) ON DELETE SET NULL,
    FOREIGN KEY (relationship_id) REFERENCES relationships (relationship_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS ai_conversations (
    conversation_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    investigation_id TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE,
    FOREIGN KEY (investigation_id) REFERENCES investigations (investigation_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS ai_messages (
    message_id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant', 'tool')),
    content TEXT NOT NULL,
    tool_calls_json TEXT DEFAULT '[]',
    provider TEXT DEFAULT '',
    model TEXT DEFAULT '',
    information_class TEXT NOT NULL DEFAULT 'ai_hypothesis' {_INFO_CLASS_CHECK},
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES ai_conversations (conversation_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS findings (
    finding_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    investigation_id TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    supporting_entity_ids_json TEXT DEFAULT '[]',
    supporting_relationship_ids_json TEXT DEFAULT '[]',
    source_record_ids_json TEXT DEFAULT '[]',
    uncertainty_notes TEXT DEFAULT '',
    analyst_label TEXT DEFAULT 'analyst',
    information_class TEXT NOT NULL DEFAULT 'ai_hypothesis' {_INFO_CLASS_CHECK},
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE,
    FOREIGN KEY (investigation_id) REFERENCES investigations (investigation_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS reports (
    report_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    investigation_id TEXT NOT NULL,
    title TEXT NOT NULL,
    question TEXT DEFAULT '',
    content_markdown TEXT DEFAULT '',
    export_path TEXT DEFAULT '',
    analyst_label TEXT DEFAULT 'analyst',
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE,
    FOREIGN KEY (investigation_id) REFERENCES investigations (investigation_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id TEXT PRIMARY KEY,
    project_id TEXT,
    investigation_id TEXT,
    event_type TEXT NOT NULL,
    entity_id TEXT,
    analyst_label TEXT DEFAULT 'analyst',
    details_json TEXT DEFAULT '{{}}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE,
    FOREIGN KEY (investigation_id) REFERENCES investigations (investigation_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS ai_provider_settings (
    provider TEXT PRIMARY KEY,
    base_url TEXT NOT NULL,
    default_model TEXT NOT NULL,
    models_json TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    priority INTEGER NOT NULL DEFAULT 10,
    is_active INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_model_compat (
    compat_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    plain_ok INTEGER NOT NULL DEFAULT 0,
    single_tool_ok INTEGER NOT NULL DEFAULT 0,
    multi_tool_ok INTEGER NOT NULL DEFAULT 0,
    agent_compatible INTEGER NOT NULL DEFAULT 0,
    details_json TEXT NOT NULL DEFAULT '{{}}',
    tested_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_usage_logs (
    log_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    operation TEXT NOT NULL,
    status TEXT NOT NULL,
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    latency_ms INTEGER DEFAULT 0,
    error_message TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pending_uploads (
    upload_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    investigation_id TEXT,
    filename TEXT NOT NULL,
    file_type TEXT NOT NULL CHECK (file_type IN ('CSV', 'JSON')),
    file_size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending', 'Validated', 'Imported', 'Failed')),
    uploaded_at TEXT NOT NULL,
    staging_path TEXT NOT NULL,
    mapping_json TEXT NOT NULL DEFAULT '{{}}',
    mapping_hash TEXT NOT NULL DEFAULT '',
    validation_json TEXT NOT NULL DEFAULT '{{}}',
    error_message TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (project_id) REFERENCES projects (project_id) ON DELETE CASCADE,
    FOREIGN KEY (investigation_id) REFERENCES investigations (investigation_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS mapping_templates (
    template_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    file_type TEXT NOT NULL CHECK (file_type IN ('CSV', 'JSON')),
    mapping_json TEXT NOT NULL DEFAULT '{{}}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pending_uploads_project ON pending_uploads (project_id, status);

CREATE INDEX IF NOT EXISTS idx_investigations_project ON investigations (project_id);
CREATE INDEX IF NOT EXISTS idx_source_files_project ON source_files (project_id);
CREATE INDEX IF NOT EXISTS idx_source_records_file ON source_records (source_file_id);
CREATE INDEX IF NOT EXISTS idx_entities_project ON entities (project_id);
CREATE INDEX IF NOT EXISTS idx_entities_normalized ON entities (project_id, normalized_name);
CREATE INDEX IF NOT EXISTS idx_relationships_project ON relationships (project_id);
CREATE INDEX IF NOT EXISTS idx_relationships_source ON relationships (source_entity_id);
CREATE INDEX IF NOT EXISTS idx_relationships_target ON relationships (target_entity_id);
CREATE INDEX IF NOT EXISTS idx_merges_investigation ON investigation_entity_merges (investigation_id);
CREATE INDEX IF NOT EXISTS idx_notes_investigation ON analyst_notes (investigation_id);
CREATE INDEX IF NOT EXISTS idx_conversations_investigation ON ai_conversations (investigation_id);
CREATE INDEX IF NOT EXISTS idx_messages_conversation ON ai_messages (conversation_id);
CREATE INDEX IF NOT EXISTS idx_findings_investigation ON findings (investigation_id);
CREATE INDEX IF NOT EXISTS idx_reports_investigation ON reports (investigation_id);
CREATE INDEX IF NOT EXISTS idx_audit_project ON audit_events (project_id);
CREATE INDEX IF NOT EXISTS idx_audit_investigation ON audit_events (investigation_id);
"""


def utc_now() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    """Generate a short, readable unique identifier with a domain prefix."""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def get_db_path(db_path: str | Path | None = None) -> Path:
    """Resolve the SQLite database file path, creating its parent directory."""
    raw = str(db_path) if db_path is not None else os.getenv("DATABASE_PATH", DEFAULT_DB_PATH)
    path = Path(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection configured with WAL mode, foreign keys, and Row factory."""
    path = get_db_path(db_path)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def get_conn(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a WAL-mode SQLite connection with commit/rollback."""
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | Path | None = None) -> Path:
    """Initialize all Meow Meow tables and indexes idempotently."""
    path = get_db_path(db_path)
    with get_conn(path) as conn:
        conn.executescript(SCHEMA_SQL)
    return path
