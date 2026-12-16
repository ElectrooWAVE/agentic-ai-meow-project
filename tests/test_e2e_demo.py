"""End-to-end demo flow test: Import -> Validate -> Model -> Resolve -> Explore -> Analyse -> AI -> Verify -> Report."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from docx import Document

from ai.agent import create_conversation, run_agent
from core.anomalies import build_shared_entity_report, detect_anomalies
from core.audit import list_events
from core.db import init_db
from core.entities import extract_entities_and_relationships, make_entity_id
from core.graph import build_graph, shortest_path
from core.ingestion import ingest_file
from core.investigations import create_investigation
from core.projects import create_project
from core.provenance import add_analyst_note, get_evidence_view, promote_hypothesis_to_verified
from core.reports import REPORT_SECTIONS, generate_report
from core.resolution import find_duplicate_candidates, merge_entities

SAMPLE_DIR = Path("sample_data")


def test_complete_end_to_end_demo_flow(tmp_path, monkeypatch):
    """Run the entire scripted DEMO.md workflow against sample_data/ and verify every stage."""
    db_path = tmp_path / "e2e.db"
    uploads_dir = tmp_path / "uploads"
    reports_dir = tmp_path / "reports"
    init_db(db_path)
    monkeypatch.setenv("GROQ_API_KEY", "test_e2e_key_123456")

    # 1. Create project & 2 investigations
    proj = create_project("E2E Demo Case", db_path=db_path)
    pid = proj["project_id"]
    inv1 = create_investigation(pid, "Investigation 1 (Retail)", db_path=db_path)["investigation_id"]
    inv2 = create_investigation(pid, "Investigation 2 (Shell)", db_path=db_path)["investigation_id"]

    # 2. Import & Validate all 6 sample datasets
    for fname in ("people.csv", "accounts.csv", "transactions.csv", "phones.json", "devices.json", "complaints.json"):
        res = ingest_file(pid, (SAMPLE_DIR / fname).read_bytes(), fname, db_path=db_path, uploads_dir=uploads_dir)
        assert res["row_count"] > 0

    # 3. Model entities & relationships
    summary = extract_entities_and_relationships(pid, db_path=db_path)
    assert summary["total_entities"] == 38
    assert summary["total_relationships"] == 55

    # 4. Resolve & verify isolation (merge in inv1, inv2 unchanged)
    sugs = find_duplicate_candidates(inv1, db_path=db_path)
    assert len(sugs) >= 3
    p1 = make_entity_id("Person", "PER-001")
    p2 = make_entity_id("Person", "PER-002")
    merge = merge_entities(inv1, [p1, p2], db_path=db_path)

    G1, _ = build_graph(pid, investigation_id=inv1, db_path=db_path)
    G2, _ = build_graph(pid, investigation_id=inv2, db_path=db_path)
    assert merge["merged_entity_id"] in G1
    assert merge["merged_entity_id"] not in G2 and p1 in G2 and p2 in G2

    # 5. Explore 3-hop path
    p9 = make_entity_id("Person", "PER-009")
    sp = shortest_path(G2, p1, p9, direction="both")
    assert len(sp) == 4  # 3 hops

    # 6. Analyse anomalies & cross-investigation shared entity
    anoms = detect_anomalies(pid, investigation_id=inv1, db_path=db_path)
    assert any("TXN-901" in a["transaction_id"] for a in anoms)
    shared = build_shared_entity_report(pid, db_path=db_path)
    assert any(s["entity_id"] == make_entity_id("Person", "PER-007") for s in shared)

    # 7. Investigate with AI (scripted mock)
    conv = create_conversation(pid, inv1, title="E2E AI Chat", db_path=db_path)
    step = {"i": 0}

    def _resp(msg):
        body = {"choices": [{"message": msg}], "usage": {"prompt_tokens": 5, "completion_tokens": 5}}
        return SimpleNamespace(status_code=200, text=json.dumps(body), json=lambda: body)

    script = [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "t1",
                    "type": "function",
                    "function": {
                        "name": "save_finding",
                        "arguments": json.dumps(
                            {
                                "title": "E2E Hypothesis",
                                "explanation": "Linked PER-001 to ACC-101.",
                                "entity_ids": [p1],
                                "relationship_ids": [],
                                "record_ids": [],
                                "uncertainty": "Requires human review.",
                            }
                        ),
                    },
                }
            ],
        },
        {"role": "assistant", "content": "Saved AI Hypothesis."},
    ]

    def fake_post(url, headers=None, json=None, timeout=None):
        m = script[step["i"]]
        step["i"] += 1
        return _resp(m)

    ai_res = run_agent(
        pid, inv1, conv["conversation_id"], "Save finding for PER-001",
        provider="groq", model="mock-e2e", http_post=fake_post, db_path=db_path,
    )
    finding_id = ai_res["tool_trace"][0]["result"]["finding_id"]

    # 8. Verify Evidence & Analyst Note & explicit promotion
    note = add_analyst_note(pid, inv1, "Checked source CSV.", entity_id=p1, db_path=db_path)
    assert note["information_class"] == "analyst_note"
    ev = get_evidence_view("entity", p1, db_path=db_path)
    assert ev["found"] is True and len(ev["source_records"]) >= 1
    promoted = promote_hypothesis_to_verified(finding_id, analyst_label="lead_analyst", db_path=db_path)
    assert promoted["information_class"] == "verified_finding"

    # 9. Generate 15-section Report (Markdown + DOCX)
    rpt = generate_report(
        pid, inv1, conversation_id=conv["conversation_id"],
        title="E2E Demo Report", export_dir=reports_dir, db_path=db_path,
    )
    assert Path(rpt["export_path"]).is_file()
    doc = Document(rpt["export_path"])
    doc_text = "\n".join(p.text for p in doc.paragraphs)
    for sec in REPORT_SECTIONS:
        assert sec in doc_text

    # 10. Audit trail captures the entire lifecycle
    event_types = {e["event_type"] for e in list_events(project_id=pid, db_path=db_path)}
    assert {
        "project_created",
        "investigation_created",
        "data_imported",
        "entities_extracted",
        "entity_merged",
        "anomaly_detection_run",
        "ai_agent_run",
        "analyst_note_added",
        "finding_verified",
        "report_generated",
    }.issubset(event_types)
