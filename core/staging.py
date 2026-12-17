"""Persistent disk-backed multi-file staging queue, mapping templates, and batch import."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable

from core.audit import log_event
from core.db import get_conn, new_id, utc_now
from core.ingestion import (
    DuplicateFileError,
    IngestionError,
    UNMAPPED_OPTION,
    _parse_json,
    ingest_staged_file,
    suggest_mapping,
    validate_records,
)

LOGGER = logging.getLogger(__name__)

DEFAULT_PENDING_DIR = Path("data/pending_uploads")
MAX_FILE_SIZE_BYTES = 200 * 1024 * 1024  # 200 MB
SUPPORTED_EXTENSIONS = {".csv", ".json"}

# In-process validation cache keyed by (sha256, mapping_hash)
_VALIDATION_CACHE: dict[tuple[str, str], dict[str, Any]] = {}


def compute_file_sha256(path: str | Path) -> str:
    """Stream-compute SHA-256 of a file on disk without loading it all into RAM."""
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def compute_mapping_hash(mapping: dict[str, str] | None) -> str:
    """Compute a deterministic hash for a column-mapping dict."""
    canonical = json.dumps(mapping or {}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _pending_dir_for(project_id: str, pending_dir: str | Path | None = None) -> Path:
    base = Path(pending_dir) if pending_dir is not None else DEFAULT_PENDING_DIR
    target = base / project_id
    target.mkdir(parents=True, exist_ok=True)
    return target


def _write_atomic(dest_path: Path, data: bytes) -> None:
    """Atomically write bytes to dest_path using a temp file and os.replace."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(dest_path.parent), prefix=".tmp_", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, dest_path)
    except Exception:
        try:
            Path(tmp_name).unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _stream_csv_preview(path: Path, max_preview: int = 10) -> dict[str, Any]:
    """Stream a CSV file on disk to extract columns, total row count, and sample rows."""
    if path.stat().st_size == 0:
        raise IngestionError("The CSV file is empty.")

    columns: list[str] = []
    preview: list[dict[str, Any]] = []
    row_count = 0

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames or any(h is None or not str(h).strip() for h in reader.fieldnames):
                raise IngestionError("The CSV file is missing valid column headers.")
            raw_fields = list(reader.fieldnames)
            columns = [str(col).strip() for col in raw_fields]
            for row_idx, row in enumerate(reader, start=1):
                if None in row:
                    raise IngestionError(
                        f"Malformed CSV at row {row_idx}: found more values than header columns."
                    )
                row_count += 1
                if len(preview) < max_preview:
                    preview.append({col: row.get(orig, "") for col, orig in zip(columns, raw_fields)})
    except UnicodeDecodeError as exc:
        raise IngestionError(f"File is not valid UTF-8 text: {exc}") from exc

    if row_count == 0:
        raise IngestionError("The CSV file contains headers but no data rows.")
    return {"columns": columns, "row_count": row_count, "preview": preview}


def _stream_json_preview(path: Path, max_preview: int = 10) -> dict[str, Any]:
    """Parse a JSON file on disk and return columns, total count, and sample records."""
    if path.stat().st_size == 0:
        raise IngestionError("The JSON file is empty.")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestionError(f"File is not valid UTF-8 text: {exc}") from exc
    columns, records = _parse_json(text)
    return {"columns": columns, "row_count": len(records), "preview": records[:max_preview]}


def preview_staged_file(
    upload_id: str,
    *,
    max_preview: int = 10,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Return memory-safe preview metadata for a staged file without mutating DB."""
    row = get_pending_upload(upload_id, db_path=db_path)
    if row is None:
        raise IngestionError(f"Staged upload not found: {upload_id}")
    path = Path(row["staging_path"])
    if not path.is_file():
        return {
            "upload_id": upload_id,
            "filename": row["filename"],
            "file_type": row["file_type"],
            "columns": [],
            "row_count": 0,
            "preview": [],
            "error": row["error_message"] or "staged file missing",
        }
    try:
        if row["file_type"] == "CSV":
            info = _stream_csv_preview(path, max_preview=max_preview)
        else:
            info = _stream_json_preview(path, max_preview=max_preview)
        return {
            "upload_id": upload_id,
            "filename": row["filename"],
            "file_type": row["file_type"],
            "columns": info["columns"],
            "row_count": info["row_count"],
            "preview": info["preview"],
            "error": "",
        }
    except IngestionError as exc:
        return {
            "upload_id": upload_id,
            "filename": row["filename"],
            "file_type": row["file_type"],
            "columns": [],
            "row_count": 0,
            "preview": [],
            "error": str(exc),
        }


def _validate_csv_chunked(
    path: Path,
    mapping: dict[str, str],
    chunk_size: int = 2000,
) -> dict[str, Any]:
    """Validate a CSV file in memory-safe chunks using core.ingestion.validate_records."""
    issues: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []
    invalid_rows: set[int] = set()
    missing_counts: dict[str, int] = {}
    total_rows = 0

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames or any(h is None or not str(h).strip() for h in reader.fieldnames):
                raise IngestionError("The CSV file is missing valid column headers.")
            raw_fields = list(reader.fieldnames)
            columns = [str(col).strip() for col in raw_fields]

            chunk: list[dict[str, Any]] = []
            chunk_start_row = 1

            def _flush(buf: list[dict[str, Any]], start_row: int) -> None:
                res = validate_records(buf, mapping)
                for inv in res.get("invalid_values", []):
                    global_row = start_row + int(inv["row"]) - 1
                    invalid_rows.add(global_row)
                    col = inv["column"]
                    val = inv["value"]
                    target_attr = mapping.get(col, UNMAPPED_OPTION)
                    kind = "amount" if target_attr == "transaction_amount" else "timestamp"
                    msg = f"Row {global_row}, column '{col}': invalid {kind} '{val}'."
                    errors.append(msg)
                    issues.append({"severity": "Error", "row": global_row, "column": col, "message": msg})
                for col, cnt in res.get("missing_counts", {}).items():
                    missing_counts[col] = missing_counts.get(col, 0) + int(cnt)

            for row_idx, row in enumerate(reader, start=1):
                if None in row:
                    raise IngestionError(
                        f"Malformed CSV at row {row_idx}: found more values than header columns."
                    )
                total_rows += 1
                chunk.append({col: row.get(orig, "") for col, orig in zip(columns, raw_fields)})
                if len(chunk) >= chunk_size:
                    _flush(chunk, chunk_start_row)
                    chunk = []
                    chunk_start_row = total_rows + 1

            if chunk:
                _flush(chunk, chunk_start_row)
    except UnicodeDecodeError as exc:
        raise IngestionError(f"File is not valid UTF-8 text: {exc}") from exc

    if total_rows == 0:
        raise IngestionError("The CSV file contains headers but no data rows.")

    for col, cnt in missing_counts.items():
        wmsg = f"Column '{col}' has {cnt} missing/empty value(s)."
        warnings.append(wmsg)
        issues.append({"severity": "Warning", "row": "—", "column": col, "message": wmsg})

    valid_count = max(0, total_rows - len(invalid_rows))
    return {
        "valid": len(errors) == 0,
        "row_count": total_rows,
        "valid_count": valid_count,
        "invalid_count": len(invalid_rows),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "issues": issues,
        "missing_counts": missing_counts,
    }


def _validate_json_file(path: Path, mapping: dict[str, str]) -> dict[str, Any]:
    """Validate a JSON file using core.ingestion.validate_records."""
    if path.stat().st_size == 0:
        raise IngestionError("The JSON file is empty.")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestionError(f"File is not valid UTF-8 text: {exc}") from exc

    _, records = _parse_json(text)
    res = validate_records(records, mapping)
    issues: list[dict[str, Any]] = []
    invalid_rows = {int(inv["row"]) for inv in res.get("invalid_values", [])}

    for inv, err_msg in zip(res.get("invalid_values", []), res.get("errors", [])):
        issues.append(
            {
                "severity": "Error",
                "row": inv["row"],
                "column": inv["column"],
                "message": err_msg,
            }
        )
    for col, cnt in res.get("missing_counts", {}).items():
        wmsg = f"Column '{col}' has {cnt} missing/empty value(s)."
        issues.append({"severity": "Warning", "row": "—", "column": col, "message": wmsg})

    total_rows = res["row_count"]
    return {
        "valid": res["valid"],
        "row_count": total_rows,
        "valid_count": max(0, total_rows - len(invalid_rows)),
        "invalid_count": len(invalid_rows),
        "error_count": len(res["errors"]),
        "warning_count": len(res["warnings"]),
        "errors": res["errors"],
        "warnings": res["warnings"],
        "issues": issues,
        "missing_counts": res["missing_counts"],
    }


def validate_staged_file(
    upload_id: str,
    *,
    force: bool = False,
    chunk_size: int = 2000,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate a staged file (cached by sha256 + mapping_hash) and update its DB status."""
    row = get_pending_upload(upload_id, db_path=db_path)
    if row is None:
        raise IngestionError(f"Staged upload not found: {upload_id}")

    path = Path(row["staging_path"])
    if not path.is_file():
        err = "staged file missing"
        with get_conn(db_path) as conn:
            conn.execute(
                "UPDATE pending_uploads SET status = 'Failed', error_message = ? WHERE upload_id = ?",
                (err, upload_id),
            )
        return {
            "valid": False,
            "row_count": 0,
            "valid_count": 0,
            "invalid_count": 0,
            "error_count": 1,
            "warning_count": 0,
            "errors": [err],
            "warnings": [],
            "issues": [{"severity": "Error", "row": "—", "column": "—", "message": err}],
        }

    mapping = json.loads(row["mapping_json"] or "{}")
    mhash = compute_mapping_hash(mapping)
    cache_key = (row["sha256"], mhash)

    if not force and row["mapping_hash"] == mhash and row["validation_json"] not in ("", "{}"):
        cached_db = json.loads(row["validation_json"])
        if "issues" in cached_db:
            return cached_db

    if not force and cache_key in _VALIDATION_CACHE:
        result = _VALIDATION_CACHE[cache_key]
    else:
        try:
            if row["file_type"] == "CSV":
                result = _validate_csv_chunked(path, mapping, chunk_size=chunk_size)
            else:
                result = _validate_json_file(path, mapping)
            _VALIDATION_CACHE[cache_key] = result
        except IngestionError as exc:
            err_msg = str(exc)
            result = {
                "valid": False,
                "row_count": 0,
                "valid_count": 0,
                "invalid_count": 0,
                "error_count": 1,
                "warning_count": 0,
                "errors": [err_msg],
                "warnings": [],
                "issues": [{"severity": "Error", "row": "—", "column": "—", "message": err_msg}],
                "missing_counts": {},
            }

    new_status = "Validated" if result["valid"] else "Failed"
    err_summary = result["errors"][0] if result["errors"] else ""
    with get_conn(db_path) as conn:
        conn.execute(
            """
            UPDATE pending_uploads
            SET status = ?, mapping_hash = ?, validation_json = ?, error_message = ?
            WHERE upload_id = ?
            """,
            (
                new_status,
                mhash,
                json.dumps(result, ensure_ascii=False, default=str),
                err_summary,
                upload_id,
            ),
        )
    return result


def stage_files(
    project_id: str,
    uploaded_items: list[tuple[str, bytes]],
    *,
    investigation_id: str | None = None,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
    pending_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Stage one or more (filename, bytes) items onto disk and into pending_uploads."""
    if not uploaded_items:
        return {"staged": [], "skipped": []}

    label = (analyst_label or "analyst").strip() or "analyst"
    proj_dir = _pending_dir_for(project_id, pending_dir)
    staged: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    with get_conn(db_path) as conn:
        if conn.execute("SELECT 1 FROM projects WHERE project_id = ?", (project_id,)).fetchone() is None:
            raise IngestionError(f"Project not found: {project_id}")

        existing_pending = {
            r["sha256"]: r["filename"]
            for r in conn.execute(
                "SELECT sha256, filename FROM pending_uploads WHERE project_id = ? AND status != 'Imported'",
                (project_id,),
            ).fetchall()
        }
        existing_imported = {
            r["sha256"]: (r["filename"], r["import_timestamp"])
            for r in conn.execute(
                "SELECT sha256, filename, import_timestamp FROM source_files WHERE project_id = ?",
                (project_id,),
            ).fetchall()
        }

    batch_hashes: set[str] = set()

    for orig_filename, file_bytes in uploaded_items:
        safe_display = Path(orig_filename).name
        ext = Path(safe_display).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            skipped.append({"filename": safe_display, "reason": f"unsupported file type '{ext or 'none'}'"})
            continue
        if len(file_bytes) > MAX_FILE_SIZE_BYTES:
            skipped.append({"filename": safe_display, "reason": "exceeds 200 MB size limit"})
            continue

        sha256 = hashlib.sha256(file_bytes).hexdigest()
        if sha256 in batch_hashes or sha256 in existing_pending:
            skipped.append({"filename": safe_display, "reason": "already in queue"})
            continue
        if sha256 in existing_imported:
            _, imp_ts = existing_imported[sha256]
            skipped.append({"filename": safe_display, "reason": f"already imported on {imp_ts[:10]}"})
            continue

        upload_id = f"upl_{uuid.uuid4().hex[:12]}"
        file_type = "CSV" if ext == ".csv" else "JSON"
        dest_path = proj_dir / f"{upload_id}{ext}"
        _write_atomic(dest_path, file_bytes)

        uploaded_at = utc_now()
        init_mapping: dict[str, str] = {}
        init_error = ""
        try:
            prev = _stream_csv_preview(dest_path, 1) if file_type == "CSV" else _stream_json_preview(dest_path, 1)
            init_mapping = suggest_mapping(prev["columns"])
        except IngestionError as exc:
            init_error = str(exc)

        mhash = compute_mapping_hash(init_mapping)
        with get_conn(db_path) as conn:
            conn.execute(
                """
                INSERT INTO pending_uploads (
                    upload_id, project_id, investigation_id, filename,
                    file_type, file_size, sha256, status, uploaded_at,
                    staging_path, mapping_json, mapping_hash, validation_json, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', ?)
                """,
                (
                    upload_id,
                    project_id,
                    investigation_id,
                    safe_display,
                    file_type,
                    len(file_bytes),
                    sha256,
                    "Failed" if init_error else "Pending",
                    uploaded_at,
                    str(dest_path),
                    json.dumps(init_mapping, ensure_ascii=False),
                    mhash,
                    init_error,
                ),
            )
            batch_hashes.add(sha256)
            existing_pending[sha256] = safe_display

        if not init_error:
            validate_staged_file(upload_id, db_path=db_path)
        else:
            # Store parse error in validation_json for UI consistency
            err_val = {
                "valid": False,
                "row_count": 0,
                "valid_count": 0,
                "invalid_count": 0,
                "error_count": 1,
                "warning_count": 0,
                "errors": [init_error],
                "warnings": [],
                "issues": [{"severity": "Error", "row": "—", "column": "—", "message": init_error}],
            }
            with get_conn(db_path) as conn:
                conn.execute(
                    "UPDATE pending_uploads SET validation_json = ? WHERE upload_id = ?",
                    (json.dumps(err_val), upload_id),
                )

        staged_row = get_pending_upload(upload_id, db_path=db_path)
        if staged_row:
            staged.append(staged_row)

    if staged:
        log_event(
            project_id=project_id,
            investigation_id=investigation_id,
            event_type="files_staged",
            entity_id=None,
            analyst_label=label,
            details={"count": len(staged), "filenames": [s["filename"] for s in staged]},
            db_path=db_path,
        )

    return {"staged": staged, "skipped": skipped}


def get_pending_upload(upload_id: str, *, db_path: str | Path | None = None) -> dict[str, Any] | None:
    """Fetch a single staged upload row by upload_id."""
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM pending_uploads WHERE upload_id = ?", (upload_id,)).fetchone()
    return dict(row) if row else None


def list_pending_uploads(
    project_id: str,
    *,
    include_imported: bool = False,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """List queued uploads for a project, oldest first."""
    clause = "project_id = ?" if include_imported else "project_id = ? AND status != 'Imported'"
    with get_conn(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM pending_uploads WHERE {clause} ORDER BY uploaded_at ASC, rowid ASC",
            (project_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def reconcile_staging(
    project_id: str,
    *,
    db_path: str | Path | None = None,
    pending_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Verify staged files on disk match DB rows; flag missing files and log orphans."""
    missing_ids: list[str] = []
    orphan_files: list[str] = []

    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT upload_id, staging_path, status FROM pending_uploads WHERE project_id = ? AND status != 'Imported'",
            (project_id,),
        ).fetchall()
        known_paths = {str(Path(r["staging_path"]).resolve()) for r in rows}

        for r in rows:
            if not Path(r["staging_path"]).is_file():
                missing_ids.append(r["upload_id"])
                conn.execute(
                    "UPDATE pending_uploads SET status = 'Failed', error_message = 'staged file missing' WHERE upload_id = ?",
                    (r["upload_id"],),
                )

    proj_dir = (Path(pending_dir) if pending_dir is not None else DEFAULT_PENDING_DIR) / project_id
    if proj_dir.is_dir():
        for disk_file in proj_dir.iterdir():
            if disk_file.is_file() and str(disk_file.resolve()) not in known_paths:
                orphan_files.append(str(disk_file))
                LOGGER.warning("Orphan staged file found on disk (not deleted): %s", disk_file)

    return {"missing_upload_ids": missing_ids, "orphan_files": orphan_files}


def update_mapping(
    upload_id: str,
    mapping: dict[str, str],
    *,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Update a file's column mapping; invalidates old validation and revalidates."""
    row = get_pending_upload(upload_id, db_path=db_path)
    if row is None:
        raise IngestionError(f"Staged upload not found: {upload_id}")

    new_hash = compute_mapping_hash(mapping)
    if new_hash == row["mapping_hash"]:
        return json.loads(row["validation_json"] or "{}")

    with get_conn(db_path) as conn:
        conn.execute(
            """
            UPDATE pending_uploads
            SET mapping_json = ?, status = 'Pending', validation_json = '{}', error_message = ''
            WHERE upload_id = ?
            """,
            (json.dumps(mapping, ensure_ascii=False), upload_id),
        )
        log_event(
            project_id=row["project_id"],
            investigation_id=row["investigation_id"],
            event_type="mapping_saved",
            entity_id=upload_id,
            analyst_label=analyst_label,
            details={"filename": row["filename"], "mapping_hash": new_hash},
            conn=conn,
        )

    return validate_staged_file(upload_id, force=True, db_path=db_path)


def remove_staged_file(
    upload_id: str,
    *,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> bool:
    """Delete one staged file from disk and DB, logging an audit event."""
    row = get_pending_upload(upload_id, db_path=db_path)
    if row is None:
        return False

    Path(row["staging_path"]).unlink(missing_ok=True)
    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM pending_uploads WHERE upload_id = ?", (upload_id,))
        log_event(
            project_id=row["project_id"],
            investigation_id=row["investigation_id"],
            event_type="file_removed",
            entity_id=upload_id,
            analyst_label=analyst_label,
            details={"filename": row["filename"]},
            conn=conn,
        )
    return True


def clear_queue(
    project_id: str,
    *,
    investigation_id: str | None = None,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> int:
    """Remove all non-imported staged files and rows for a project."""
    rows = list_pending_uploads(project_id, include_imported=False, db_path=db_path)
    for r in rows:
        Path(r["staging_path"]).unlink(missing_ok=True)

    with get_conn(db_path) as conn:
        conn.execute(
            "DELETE FROM pending_uploads WHERE project_id = ? AND status != 'Imported'",
            (project_id,),
        )
        log_event(
            project_id=project_id,
            investigation_id=investigation_id,
            event_type="queue_cleared",
            entity_id=None,
            analyst_label=analyst_label,
            details={"removed_count": len(rows)},
            conn=conn,
        )
    return len(rows)


# ---------------------------------------------------------------------------
# Mapping templates
# ---------------------------------------------------------------------------

def save_mapping_template(
    name: str,
    file_type: str,
    mapping: dict[str, str],
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Save a reusable column mapping template."""
    cleaned = (name or "").strip()
    if not cleaned:
        raise ValueError("Template name cannot be empty.")
    ft = file_type.upper()
    if ft not in ("CSV", "JSON"):
        raise ValueError("file_type must be CSV or JSON.")
    tid = new_id("tpl")
    created_at = utc_now()
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT INTO mapping_templates (template_id, name, file_type, mapping_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (tid, cleaned, ft, json.dumps(mapping, ensure_ascii=False), created_at),
        )
    return {"template_id": tid, "name": cleaned, "file_type": ft, "mapping": mapping, "created_at": created_at}


def list_mapping_templates(
    *,
    file_type: str | None = None,
    columns: list[str] | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """List mapping templates, optionally filtered to those overlapping given columns."""
    with get_conn(db_path) as conn:
        if file_type:
            rows = conn.execute(
                "SELECT * FROM mapping_templates WHERE file_type = ? ORDER BY created_at DESC",
                (file_type.upper(),),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM mapping_templates ORDER BY created_at DESC").fetchall()

    col_set = set(columns) if columns is not None else None
    result: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        m = json.loads(item.get("mapping_json") or "{}")
        item["mapping"] = m
        if col_set is not None and not (set(m.keys()) & col_set):
            continue
        result.append(item)
    return result


def apply_mapping_template(
    upload_id: str,
    template_id: str,
    *,
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Explicitly apply a mapping template to a staged file's overlapping columns."""
    row = get_pending_upload(upload_id, db_path=db_path)
    if row is None:
        raise IngestionError(f"Staged upload not found: {upload_id}")
    with get_conn(db_path) as conn:
        tpl = conn.execute("SELECT * FROM mapping_templates WHERE template_id = ?", (template_id,)).fetchone()
    if tpl is None:
        raise IngestionError(f"Mapping template not found: {template_id}")

    current = json.loads(row["mapping_json"] or "{}")
    tpl_map = json.loads(tpl["mapping_json"] or "{}")
    updated = dict(current)
    for col in current.keys():
        if col in tpl_map:
            updated[col] = tpl_map[col]
    return update_mapping(upload_id, updated, analyst_label=analyst_label, db_path=db_path)


# ---------------------------------------------------------------------------
# Import execution (per-file transaction + archive verification)
# ---------------------------------------------------------------------------

def import_staged_upload(
    upload_id: str,
    *,
    source_system: str = "",
    analyst_label: str = "analyst",
    db_path: str | Path | None = None,
    uploads_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Import one Validated staged file in its own transaction and verify archive before cleanup."""
    row = get_pending_upload(upload_id, db_path=db_path)
    if row is None:
        raise IngestionError(f"Staged upload not found: {upload_id}")

    pid = row["project_id"]
    iid = row["investigation_id"]
    label = (analyst_label or "analyst").strip() or "analyst"
    staged_path = Path(row["staging_path"])

    log_event(
        project_id=pid,
        investigation_id=iid,
        event_type="import_started",
        entity_id=upload_id,
        analyst_label=label,
        details={"filename": row["filename"]},
        db_path=db_path,
    )

    try:
        if not staged_path.is_file():
            raise IngestionError("staged file missing")

        actual_hash = compute_file_sha256(staged_path)
        if actual_hash != row["sha256"]:
            raise IngestionError("SHA-256 mismatch: staged file on disk does not match recorded hash.")

        mapping = json.loads(row["mapping_json"] or "{}")
        res = ingest_staged_file(
            project_id=pid,
            file_path=staged_path,
            filename=row["filename"],
            mapping=mapping,
            source_system=source_system,
            analyst_label=label,
            investigation_id=iid,
            db_path=db_path,
            uploads_dir=uploads_dir,
        )

        # Verify archived file exists and its SHA-256 matches before deleting staged file.
        archived_path = Path(res["stored_path"])
        if not archived_path.is_file() or compute_file_sha256(archived_path) != row["sha256"]:
            raise IngestionError("Archive verification failed after import; staged file preserved.")

        with get_conn(db_path) as conn:
            conn.execute(
                "UPDATE pending_uploads SET status = 'Imported', error_message = '' WHERE upload_id = ?",
                (upload_id,),
            )
            log_event(
                project_id=pid,
                investigation_id=iid,
                event_type="import_succeeded",
                entity_id=upload_id,
                analyst_label=label,
                details={"filename": row["filename"], "row_count": res["row_count"]},
                conn=conn,
            )

        staged_path.unlink(missing_ok=True)
        return {
            "upload_id": upload_id,
            "filename": row["filename"],
            "outcome": "Imported",
            "records_imported": res["row_count"],
            "reason": "Imported and archive verified",
        }
    except (DuplicateFileError, IngestionError, Exception) as exc:
        err = str(exc)
        with get_conn(db_path) as conn:
            conn.execute(
                "UPDATE pending_uploads SET status = 'Failed', error_message = ? WHERE upload_id = ?",
                (err, upload_id),
            )
            log_event(
                project_id=pid,
                investigation_id=iid,
                event_type="import_failed",
                entity_id=upload_id,
                analyst_label=label,
                details={"filename": row["filename"], "error": err},
                conn=conn,
            )
        return {
            "upload_id": upload_id,
            "filename": row["filename"],
            "outcome": "Failed",
            "records_imported": 0,
            "reason": err,
        }


def import_all_valid(
    project_id: str,
    *,
    source_system: str = "",
    analyst_label: str = "analyst",
    progress_cb: Callable[[int, int, str], None] | None = None,
    db_path: str | Path | None = None,
    uploads_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Sequentially import all Validated queued files; each file is its own transaction."""
    queue = list_pending_uploads(project_id, include_imported=False, db_path=db_path)
    total = len(queue)
    results: list[dict[str, Any]] = []

    for idx, item in enumerate(queue, start=1):
        if progress_cb is not None:
            progress_cb(idx, total, item["filename"])
        if item["status"] != "Validated":
            results.append(
                {
                    "upload_id": item["upload_id"],
                    "filename": item["filename"],
                    "outcome": "Skipped-invalid",
                    "records_imported": 0,
                    "reason": item["error_message"] or f"Status is {item['status']}",
                }
            )
            continue

        outcome = import_staged_upload(
            item["upload_id"],
            source_system=source_system,
            analyst_label=analyst_label,
            db_path=db_path,
            uploads_dir=uploads_dir,
        )
        results.append(outcome)

    return results
