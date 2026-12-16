"""Tests for analyst notes, hypothesis promotion, evidence viewer, 15-section reports, DOCX, and audit filters."""

from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document

from ai.tools import execute_tool
from core.audit import list_events
from core.db import init_db
from core.entities import extract_entities_and_relationships, make_entity_id
from core.ingestion import ingest_file
from core.investigations import create_investigation
from core.projects import create_project
from core.provenance import (
    add_analyst_note,
    append_transformation,
    get_evidence_view,
    list_analyst_notes,
    promote_hypothesis_to_verified,
)
from core.relationships import list_relationships
from core.reports import REPORT_SECTIONS, generate_report, list_reports

SAMPLE_DIR = Path("sample_data")


@pytest.fixture()
def p5_env(tmp_path):
    """Project loaded with sample data and two investigations."""
    db_path = tmp_path / "p5_test.db"
    uploads_dir = tmp_path / "uploads"
    reports_dir = tmp_path / "reports"
    init_db(db_path)

    proj = create_project("Evidence Case", db_path=db_path)
    pid = proj["project_id"]
    for fname in ("people.csv", "accounts.csv", "transactions.csv", "phones.json", "devices.json", "complaints.json"):
        ingest_file(pid, (SAMPLE_DIR / fname).read_bytes(), fname, db_path=db_path, uploads_dir=uploads_dir)
    extract_entities_and_relationships(pid, db_path=db_path)

    inv_a = create_investigation(pid, "Case A", db_path=db_path)
    inv_b = create_investigation(pid, "Case B", db_path=db_path)
    return {
        "db_path": db_path,
        "reports_dir": reports_dir,
        "project_id": pid,
        "inv_a": inv_a["investigation_id"],
        "inv_b": inv_b["investigation_id"],
    }


def test_analyst_note_never_becomes_verified_automatically(p5_env):
    """Analyst notes stay information_class='analyst_note' and are scoped properly."""
    pid = p5_env["project_id"]
    inv_a = p5_env["inv_a"]
    db_path = p5_env["db_path"]
    per001 = make_entity_id("Person", "PER-001")

    note = add_analyst_note(pid, inv_a, "Check KYC signature date.", entity_id=per001, analyst_label="alice", db_path=db_path)
    assert note["information_class"] == "analyst_note"

    listed = list_analyst_notes(pid, investigation_id=inv_a, entity_id=per001, db_path=db_path)
    assert len(listed) == 1
    assert listed[0]["information_class"] == "analyst_note"
    assert listed[0]["analyst_label"] == "alice"


def test_promotion_requires_supporting_ids(p5_env):
    """Only explicit promotion WITH supporting IDs turns AI Hypothesis into Verified Finding."""
    pid = p5_env["project_id"]
    inv_a = p5_env["inv_a"]
    db_path = p5_env["db_path"]
    per001 = make_entity_id("Person", "PER-001")

    # Unsupported hypothesis cannot be promoted
    hyp_empty = execute_tool(
        "save_finding",
        {
            "title": "Unsupported Hunch",
            "explanation": "No IDs attached.",
            "entity_ids": [],
            "relationship_ids": [],
            "record_ids": [],
            "uncertainty": "High",
        },
        project_id=pid,
        investigation_id=inv_a,
        db_path=db_path,
    )
    with pytest.raises(ValueError, match="supporting"):
        promote_hypothesis_to_verified(hyp_empty["finding_id"], analyst_label="bob", db_path=db_path)

    # Supported hypothesis promotes cleanly
    hyp_ok = execute_tool(
        "save_finding",
        {
            "title": "Verified Ownership",
            "explanation": "ACC-101 owned by PER-001 per accounts.csv.",
            "entity_ids": [per001],
            "relationship_ids": [],
            "record_ids": [],
            "uncertainty": "Low",
        },
        project_id=pid,
        investigation_id=inv_a,
        db_path=db_path,
    )
    promoted = promote_hypothesis_to_verified(hyp_ok["finding_id"], analyst_label="bob", db_path=db_path)
    assert promoted["information_class"] == "verified_finding"

    evts = list_events(project_id=pid, event_type="finding_verified", db_path=db_path)
    assert len(evts) == 1


def test_report_has_all_15_sections_separates_findings_and_docx_opens(p5_env):
    """Report contains all 15 PRD sections, separates verified vs hypothesis, logs audit, and DOCX opens."""
    pid = p5_env["project_id"]
    inv_a = p5_env["inv_a"]
    db_path = p5_env["db_path"]
    per001 = make_entity_id("Person", "PER-001")

    add_analyst_note(pid, inv_a, "Pending call log check.", entity_id=per001, analyst_label="alice", db_path=db_path)

    f_verified = execute_tool(
        "save_finding",
        {
            "title": "CONFIRMED_ALPHA_FACT",
            "explanation": "Confirmed ownership link.",
            "entity_ids": [per001],
            "relationship_ids": [],
            "record_ids": [],
            "uncertainty": "Low",
        },
        project_id=pid,
        investigation_id=inv_a,
        db_path=db_path,
    )
    promote_hypothesis_to_verified(f_verified["finding_id"], analyst_label="alice", db_path=db_path)

    execute_tool(
        "save_finding",
        {
            "title": "SPECULATIVE_BETA_HYPOTHESIS",
            "explanation": "Possible proxy relationship.",
            "entity_ids": [per001],
            "relationship_ids": [],
            "record_ids": [],
            "uncertainty": "High",
        },
        project_id=pid,
        investigation_id=inv_a,
        db_path=db_path,
    )

    rpt = generate_report(
        pid, inv_a,
        title="Case A Brief",
        question="What connects PER-001 to ACC-109?",
        analyst_label="alice",
        export_dir=p5_env["reports_dir"],
        db_path=db_path,
    )

    md = rpt["content_markdown"]
    assert len(REPORT_SECTIONS) == 15
    for heading in REPORT_SECTIONS:
        assert f"## {heading}" in md

    # Verify strict section separation: Verified in section 7, Hypothesis in section 13!
    sec7 = md.split(REPORT_SECTIONS[6])[1].split(REPORT_SECTIONS[7])[0]
    sec13 = md.split(REPORT_SECTIONS[12])[1].split(REPORT_SECTIONS[13])[0]
    assert "CONFIRMED_ALPHA_FACT" in sec7
    assert "SPECULATIVE_BETA_HYPOTHESIS" not in sec7
    assert "SPECULATIVE_BETA_HYPOTHESIS" in sec13
    assert "CONFIRMED_ALPHA_FACT" not in sec13

    # Verify DOCX opens cleanly and contains all 15 headings
    docx_path = Path(rpt["export_path"])
    assert docx_path.is_file()
    doc = Document(str(docx_path))
    doc_text = "\n".join(p.text for p in doc.paragraphs)
    for heading in REPORT_SECTIONS:
        assert heading in doc_text

    # Audit logged and listed
    assert len(list_reports(pid, investigation_id=inv_a, db_path=db_path)) == 1
    assert len(list_events(project_id=pid, event_type="report_generated", db_path=db_path)) == 1


def test_evidence_viewer_returns_exact_record_and_history(p5_env):
    """Evidence viewer fetches original source record, file, SHA-256, row_ref, and transformation history."""
    pid = p5_env["project_id"]
    db_path = p5_env["db_path"]

    rels = list_relationships(pid, relationship_type="owns", db_path=db_path)
    rel = rels[0]
    append_transformation(rel["relationship_id"], "reviewed_by_analyst", analyst_label="alice", db_path=db_path)

    ev = get_evidence_view("relationship", rel["relationship_id"], db_path=db_path)
    assert ev["found"] is True
    assert len(ev["source_records"]) >= 1
    sr = ev["source_records"][0]
    assert sr["source_record_id"] == rel["source_record_id"]
    assert sr["filename"]
    assert len(sr["sha256"]) == 64
    assert sr["row_ref"]
    assert sr["import_timestamp"]
    assert any(h["action"] == "reviewed_by_analyst" for h in ev["transformation_history"])


def test_audit_filters_work(p5_env):
    """Audit log filters by investigation, event type, entity, analyst label, and date range."""
    pid = p5_env["project_id"]
    inv_a = p5_env["inv_a"]
    inv_b = p5_env["inv_b"]
    db_path = p5_env["db_path"]
    per001 = make_entity_id("Person", "PER-001")

    add_analyst_note(pid, inv_a, "Note A", entity_id=per001, analyst_label="alice", db_path=db_path)
    add_analyst_note(pid, inv_b, "Note B", entity_id=per001, analyst_label="bob", db_path=db_path)

    res_inv = list_events(project_id=pid, investigation_id=inv_a, event_type="analyst_note_added", db_path=db_path)
    assert len(res_inv) == 1 and res_inv[0]["analyst_label"] == "alice"

    res_analyst = list_events(project_id=pid, analyst_label="bob", entity_id=per001, db_path=db_path)
    assert len(res_analyst) == 1 and res_analyst[0]["investigation_id"] == inv_b

    res_future = list_events(project_id=pid, date_from="2099-01-01T00:00:00+00:00", db_path=db_path)
    assert res_future == []
