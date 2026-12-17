"""Data ingestion pipeline for CSV and JSON evidence files with provenance tracking."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from core.audit import log_event
from core.db import get_conn, new_id, utc_now

DEFAULT_UPLOADS_DIR = Path("data/uploads")
UNMAPPED_OPTION = "(keep unmapped)"

STANDARD_ATTRIBUTES = [
    UNMAPPED_OPTION,
    "person_id",
    "person_name",
    "organisation_name",
    "account_no",
    "owner_person_id",
    "owner_name",
    "source_account",
    "target_account",
    "transaction_id",
    "transaction_amount",
    "timestamp",
    "phone_id",
    "phone",
    "device_id",
    "email",
    "ip_address",
    "domain",
    "complaint_id",
    "case_ref",
    "location",
    "description",
    "status",
]

_AUTO_MAP_HINTS: dict[str, str] = {
    "customer_name": "person_name",
    "full_name": "person_name",
    "name": "person_name",
    "person_name": "person_name",
    "person_id": "person_id",
    "owner_person_id": "owner_person_id",
    "owner_name": "owner_name",
    "org": "organisation_name",
    "organisation": "organisation_name",
    "organization": "organisation_name",
    "organisation_name": "organisation_name",
    "account": "account_no",
    "account_no": "account_no",
    "account_id": "account_no",
    "source_account": "source_account",
    "from_account": "source_account",
    "target_account": "target_account",
    "to_account": "target_account",
    "transaction_id": "transaction_id",
    "txn_id": "transaction_id",
    "transaction_value": "transaction_amount",
    "transaction_amount": "transaction_amount",
    "amount": "transaction_amount",
    "timestamp": "timestamp",
    "date": "timestamp",
    "mobile": "phone",
    "phone": "phone",
    "phone_number": "phone",
    "phone_id": "phone_id",
    "device_id": "device_id",
    "email": "email",
    "ip": "ip_address",
    "ip_address": "ip_address",
    "domain": "domain",
    "url": "domain",
    "complaint_id": "complaint_id",
    "case_ref": "case_ref",
    "city": "location",
    "location": "location",
    "description": "description",
    "status": "status",
}


class IngestionError(ValueError):
    """Raised when an uploaded file cannot be parsed, validated, or imported."""


class DuplicateFileError(IngestionError):
    """Raised when a file with the same SHA-256 hash was already imported in the project."""


def compute_sha256(file_bytes: bytes) -> str:
    """Compute the lowercase hexadecimal SHA-256 digest of raw file bytes."""
    return hashlib.sha256(file_bytes).hexdigest()


def _safe_filename(filename: str) -> str:
    """Sanitize an uploaded filename for safe Windows and POSIX filesystem storage."""
    base = Path(filename).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned or "upload"


def _parse_csv(text: str) -> tuple[list[str], list[dict[str, Any]]]:
    """Parse CSV text into column headers and row dictionaries."""
    if not text.strip():
        raise IngestionError("The CSV file is empty.")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or any(h is None or not str(h).strip() for h in reader.fieldnames):
        raise IngestionError("The CSV file is missing valid column headers.")

    columns = [str(col).strip() for col in reader.fieldnames]
    records: list[dict[str, Any]] = []
    for row_idx, row in enumerate(reader, start=1):
        if None in row:
            raise IngestionError(
                f"Malformed CSV at row {row_idx}: found more values than header columns."
            )
        normalized_row = {col: row.get(orig, "") for col, orig in zip(columns, reader.fieldnames)}
        records.append(normalized_row)

    if not records:
        raise IngestionError("The CSV file contains headers but no data rows.")
    return columns, records


def _parse_json(text: str) -> tuple[list[str], list[dict[str, Any]]]:
    """Parse JSON text (list of objects or object wrapping a list) into rows."""
    if not text.strip():
        raise IngestionError("The JSON file is empty.")

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise IngestionError(f"Malformed JSON file: {exc.msg} (line {exc.lineno}, column {exc.colno}).") from exc

    if isinstance(payload, dict):
        if "records" in payload and isinstance(payload["records"], list):
            items = payload["records"]
        else:
            list_values = [v for v in payload.values() if isinstance(v, list)]
            if len(list_values) == 1:
                items = list_values[0]
            else:
                raise IngestionError(
                    "JSON object must contain a 'records' array or a single top-level array of objects."
                )
    elif isinstance(payload, list):
        items = payload
    else:
        raise IngestionError("JSON file must contain an array of record objects.")

    if not items:
        raise IngestionError("The JSON file contains no data records.")
    if not all(isinstance(item, dict) for item in items):
        raise IngestionError("Every item in the JSON array must be an object (key-value map).")

    columns: list[str] = []
    for item in items:
        for key in item.keys():
            if key not in columns:
                columns.append(str(key))

    return columns, items


def inspect_file(file_bytes: bytes, filename: str) -> dict[str, Any]:
    """Parse and inspect an uploaded CSV or JSON file without modifying the database."""
    if not file_bytes:
        raise IngestionError(f"File '{filename}' is empty (0 bytes).")

    ext = Path(filename).suffix.lower()
    if ext not in {".csv", ".json"}:
        raise IngestionError(
            f"Unsupported file format '{ext or 'unknown'}'. Only .csv and .json files are supported."
        )

    try:
        text = file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestionError(f"File '{filename}' is not valid UTF-8 text: {exc}") from exc

    if ext == ".csv":
        file_format = "csv"
        columns, records = _parse_csv(text)
    else:
        file_format = "json"
        columns, records = _parse_json(text)

    return {
        "filename": Path(filename).name,
        "file_format": file_format,
        "sha256": compute_sha256(file_bytes),
        "columns": columns,
        "row_count": len(records),
        "records": records,
        "preview": records[:10],
    }


def suggest_mapping(columns: list[str]) -> dict[str, str]:
    """Suggest standard attribute mappings for detected source columns."""
    suggested: dict[str, str] = {}
    for col in columns:
        key = col.strip().lower().replace(" ", "_")
        suggested[col] = _AUTO_MAP_HINTS.get(key, UNMAPPED_OPTION)
    return suggested


def _is_valid_timestamp(value: str) -> bool:
    """Return True if value parses as an ISO-8601 or common date string."""
    cleaned = value.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        datetime.fromisoformat(cleaned)
        return True
    except ValueError:
        return False


def validate_records(
    records: list[dict[str, Any]],
    mapping: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Validate parsed records and return structured errors, warnings, and counts."""
    errors: list[str] = []
    warnings: list[str] = []
    missing_counts: dict[str, int] = {}
    invalid_values: list[dict[str, Any]] = []

    if not records:
        errors.append("No records found to validate.")
        return {
            "valid": False,
            "errors": errors,
            "warnings": warnings,
            "missing_counts": missing_counts,
            "invalid_values": invalid_values,
            "row_count": 0,
        }

    effective_map = mapping or {}
    columns: list[str] = []
    for rec in records:
        for k in rec.keys():
            if k not in columns:
                columns.append(k)

    for col in columns:
        missing = 0
        for row_idx, rec in enumerate(records, start=1):
            val = rec.get(col)
            if val is None or str(val).strip() == "":
                missing += 1
                continue

            target_attr = effective_map.get(col, UNMAPPED_OPTION)
            text_val = str(val).strip()

            if target_attr == "transaction_amount":
                try:
                    float(text_val.replace(",", ""))
                except ValueError:
                    msg = f"Row {row_idx}, column '{col}': invalid numeric amount '{text_val}'."
                    errors.append(msg)
                    invalid_values.append({"row": row_idx, "column": col, "value": text_val})
            elif target_attr == "timestamp":
                if not _is_valid_timestamp(text_val):
                    msg = f"Row {row_idx}, column '{col}': invalid timestamp '{text_val}'."
                    errors.append(msg)
                    invalid_values.append({"row": row_idx, "column": col, "value": text_val})

        if missing > 0:
            missing_counts[col] = missing
            warnings.append(f"Column '{col}' has {missing} missing/empty value(s).")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "missing_counts": missing_counts,
        "invalid_values": invalid_values,
        "row_count": len(records),
    }


def _build_stored_record(raw_row: dict[str, Any], mapping: dict[str, str]) -> dict[str, Any]:
    """Preserve all original fields verbatim alongside mapped standard attribute metadata."""
    stored = dict(raw_row)
    mapped_fields = {
        target: raw_row.get(src)
        for src, target in mapping.items()
        if target and target != UNMAPPED_OPTION and src in raw_row
    }
    unmapped_fields = [
        src for src in raw_row.keys() if mapping.get(src, UNMAPPED_OPTION) == UNMAPPED_OPTION
    ]
    if mapped_fields or unmapped_fields:
        stored["_meow_mapping"] = {
            "mapped": mapped_fields,
            "unmapped_columns": unmapped_fields,
        }
    return stored


def ingest_file(
    project_id: str,
    file_bytes: bytes,
    filename: str,
    mapping: dict[str, str] | None = None,
    *,
    source_system: str = "",
    analyst_label: str = "analyst",
    investigation_id: str | None = None,
    db_path: str | Path | None = None,
    uploads_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Validate, archive, and import a CSV/JSON file inside a single DB transaction.

    Blocks re-imports of identical SHA-256 hashes within the same project and cleans
    up the archived upload file if the database transaction rolls back.
    """
    inspected = inspect_file(file_bytes, filename)
    effective_mapping = mapping if mapping is not None else suggest_mapping(inspected["columns"])
    validation = validate_records(inspected["records"], effective_mapping)
    if not validation["valid"]:
        raise IngestionError("Validation failed: " + " | ".join(validation["errors"][:5]))

    sha256 = inspected["sha256"]
    safe_name = _safe_filename(inspected["filename"])
    target_uploads_dir = Path(uploads_dir) if uploads_dir is not None else DEFAULT_UPLOADS_DIR
    project_upload_dir = target_uploads_dir / project_id
    stored_path = project_upload_dir / f"{sha256[:12]}_{safe_name}"

    source_file_id = new_id("srcfile")
    import_ts = utc_now()
    label = (analyst_label or "analyst").strip() or "analyst"
    wrote_file = False

    try:
        with get_conn(db_path) as conn:
            project_exists = conn.execute(
                "SELECT 1 FROM projects WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            if project_exists is None:
                raise IngestionError(f"Project not found: {project_id}")

            dup = conn.execute(
                "SELECT source_file_id, filename FROM source_files WHERE project_id = ? AND sha256 = ?",
                (project_id, sha256),
            ).fetchone()
            if dup is not None:
                raise DuplicateFileError(
                    f"Duplicate file blocked: '{inspected['filename']}' matches already-imported "
                    f"file '{dup['filename']}' (SHA-256: {sha256[:16]}...)."
                )

            project_upload_dir.mkdir(parents=True, exist_ok=True)
            if not stored_path.exists():
                stored_path.write_bytes(file_bytes)
                wrote_file = True

            conn.execute(
                """
                INSERT INTO source_files (
                    source_file_id, project_id, filename, file_format,
                    source_system, sha256, stored_path, row_count,
                    import_timestamp, analyst_label
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_file_id,
                    project_id,
                    inspected["filename"],
                    inspected["file_format"],
                    source_system.strip(),
                    sha256,
                    str(stored_path),
                    inspected["row_count"],
                    import_ts,
                    label,
                ),
            )

            prefix = "row" if inspected["file_format"] == "csv" else "item"
            for idx, rec in enumerate(inspected["records"], start=1):
                source_record_id = new_id("srcrec")
                row_ref = f"{prefix}:{idx}"
                raw_json = json.dumps(
                    _build_stored_record(rec, effective_mapping),
                    ensure_ascii=False,
                    default=str,
                )
                conn.execute(
                    """
                    INSERT INTO source_records (
                        source_record_id, project_id, source_file_id, filename,
                        sha256, row_ref, raw_json, import_timestamp,
                        analyst_label, information_class
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'source_evidence')
                    """,
                    (
                        source_record_id,
                        project_id,
                        source_file_id,
                        inspected["filename"],
                        sha256,
                        row_ref,
                        raw_json,
                        import_ts,
                        label,
                    ),
                )

            log_event(
                project_id=project_id,
                investigation_id=investigation_id,
                event_type="data_imported",
                entity_id=None,
                analyst_label=label,
                details={
                    "source_file_id": source_file_id,
                    "filename": inspected["filename"],
                    "file_format": inspected["file_format"],
                    "sha256": sha256,
                    "row_count": inspected["row_count"],
                    "mapping": effective_mapping,
                    "warnings": validation["warnings"],
                },
                conn=conn,
            )
    except Exception:
        if wrote_file and stored_path.exists():
            stored_path.unlink(missing_ok=True)
        raise

    return {
        "source_file_id": source_file_id,
        "project_id": project_id,
        "filename": inspected["filename"],
        "file_format": inspected["file_format"],
        "sha256": sha256,
        "stored_path": str(stored_path),
        "row_count": inspected["row_count"],
        "import_timestamp": import_ts,
        "analyst_label": label,
        "warnings": validation["warnings"],
    }


def ingest_staged_file(
    project_id: str,
    file_path: str | Path,
    filename: str,
    mapping: dict[str, str] | None = None,
    *,
    source_system: str = "",
    analyst_label: str = "analyst",
    investigation_id: str | None = None,
    db_path: str | Path | None = None,
    uploads_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Thin path-based wrapper around ``ingest_file`` for staged files on disk."""
    raw_bytes = Path(file_path).read_bytes()
    return ingest_file(
        project_id=project_id,
        file_bytes=raw_bytes,
        filename=filename,
        mapping=mapping,
        source_system=source_system,
        analyst_label=analyst_label,
        investigation_id=investigation_id,
        db_path=db_path,
        uploads_dir=uploads_dir,
    )


def list_imports(
    project_id: str,
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return import history for a project, newest first."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT source_file_id, project_id, filename, file_format,
                   source_system, sha256, stored_path, row_count,
                   import_timestamp, analyst_label
            FROM source_files
            WHERE project_id = ?
            ORDER BY import_timestamp DESC, rowid DESC
            """,
            (project_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def list_source_records(
    *,
    project_id: str | None = None,
    source_file_id: str | None = None,
    limit: int = 200,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return imported source records with full provenance metadata."""
    clauses: list[str] = []
    params: list[Any] = []
    if project_id:
        clauses.append("project_id = ?")
        params.append(project_id)
    if source_file_id:
        clauses.append("source_file_id = ?")
        params.append(source_file_id)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT source_record_id, project_id, source_file_id, filename,
               sha256, row_ref, raw_json, import_timestamp,
               analyst_label, information_class
        FROM source_records
        {where}
        ORDER BY rowid ASC
        LIMIT ?
    """
    params.append(limit)
    with get_conn(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]
