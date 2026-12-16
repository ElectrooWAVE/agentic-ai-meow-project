"""Investigative report generation (15 PRD sections) and export to Markdown and DOCX."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docx import Document

from core.anomalies import (
    INDICATOR_DISCLAIMER,
    build_shared_entity_report,
    detect_anomalies,
)
from core.audit import log_event
from core.db import get_conn, new_id, utc_now
from core.entities import list_entities
from core.graph import build_graph, connected_components
from core.investigations import get_investigation
from core.projects import get_project
from core.provenance import list_analyst_notes, list_findings
from core.relationships import list_relationships

DEFAULT_REPORTS_DIR = Path("data/reports")

REPORT_SECTIONS = [
    "1. Report Title",
    "2. Project and Investigation Details",
    "3. Investigative Question",
    "4. Executive Summary",
    "5. Entities Examined",
    "6. Relationships Discovered",
    "7. Analytical Findings (Verified Findings)",
    "8. Anomalies Identified",
    "9. Cross-Investigation Connections",
    "10. Supporting Source Records",
    "11. Relevant Graph Paths",
    "12. Analyst Notes",
    "13. AI Hypotheses",
    "14. Limitations and Uncertainty",
    "15. Conclusion",
]


def _write_docx(
    path: Path,
    title: str,
    sections: list[tuple[str, list[str]]],
) -> Path:
    """Write a structured 15-section DOCX document using python-docx."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.add_heading(title, level=0)
    for heading, lines in sections:
        doc.add_heading(heading, level=1)
        for line in lines:
            if line.startswith("- "):
                doc.add_paragraph(line[2:], style="List Bullet")
            else:
                doc.add_paragraph(line)
    doc.save(str(path))
    return path


def generate_report(
    project_id: str,
    investigation_id: str,
    *,
    conversation_id: str | None = None,
    title: str | None = None,
    question: str = "",
    analyst_label: str = "analyst",
    export_dir: str | Path | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Generate a 15-section investigative report (PRD 6.13) in Markdown and DOCX."""
    project = get_project(project_id, db_path=db_path)
    investigation = get_investigation(investigation_id, db_path=db_path)
    if project is None:
        raise ValueError(f"Project not found: {project_id}")
    if investigation is None:
        raise ValueError(f"Investigation not found: {investigation_id}")

    report_id = new_id("rpt")
    created_at = utc_now()
    final_title = (title or "").strip() or f"Meow Meow Report — {investigation['name']}"

    # Fetch question from conversation if not supplied.
    effective_question = question.strip()
    if not effective_question and conversation_id:
        with get_conn(db_path) as conn:
            msg = conn.execute(
                "SELECT content FROM ai_messages WHERE conversation_id = ? AND role = 'user' ORDER BY rowid ASC LIMIT 1",
                (conversation_id,),
            ).fetchone()
            if msg:
                effective_question = str(msg["content"]).strip()
    if not effective_question:
        effective_question = "General investigative assessment of project entities, relationships, and indicators."

    entities = list_entities(project_id, limit=200, db_path=db_path)
    relationships = list_relationships(project_id, limit=200, db_path=db_path)
    verified_findings = list_findings(
        project_id, investigation_id=investigation_id, information_class="verified_finding", db_path=db_path
    )
    ai_hypotheses = list_findings(
        project_id, investigation_id=investigation_id, information_class="ai_hypothesis", db_path=db_path
    )
    notes = list_analyst_notes(project_id, investigation_id=investigation_id, db_path=db_path)
    anomalies = detect_anomalies(project_id, investigation_id=investigation_id, log_audit=False, db_path=db_path)
    shared = build_shared_entity_report(project_id, db_path=db_path)
    G, _ = build_graph(project_id, investigation_id=investigation_id, db_path=db_path)
    comps = connected_components(G)

    with get_conn(db_path) as conn:
        sr_rows = conn.execute(
            """
            SELECT source_record_id, filename, row_ref, sha256, import_timestamp
            FROM source_records
            WHERE project_id = ?
            ORDER BY rowid ASC
            LIMIT 100
            """,
            (project_id,),
        ).fetchall()

    # Build exact 15 sections keeping Verified Findings and AI Hypotheses strictly separate!
    sections: list[tuple[str, list[str]]] = [
        (
            REPORT_SECTIONS[0],
            [final_title],
        ),
        (
            REPORT_SECTIONS[1],
            [
                f"Report ID: {report_id}",
                f"Project: {project['name']} ({project_id})",
                f"Investigation: {investigation['name']} ({investigation_id})",
                f"Generated At: {created_at}",
                f"Prepared By: {analyst_label}",
            ],
        ),
        (
            REPORT_SECTIONS[2],
            [effective_question],
        ),
        (
            REPORT_SECTIONS[3],
            [
                f"Examined {len(entities)} entity(ies), {len(relationships)} relationship(s), "
                f"{len(anomalies)} anomaly indicator(s), {len(shared)} cross-investigation shared entity(ies), "
                f"{len(verified_findings)} verified finding(s), and {len(ai_hypotheses)} AI hypothesis(es).",
                "Verified Findings and AI Hypotheses are reported in separate sections below.",
            ],
        ),
        (
            REPORT_SECTIONS[4],
            [
                f"- {e['name']} ({e['entity_type']}, ID: {e['entity_id']}, class: {e['information_class']})"
                for e in entities[:50]
            ] or ["No entities recorded."],
        ),
        (
            REPORT_SECTIONS[5],
            [
                f"- {r['source_name']} --{r['relationship_type']}--> {r['target_name']} "
                f"(ID: {r['relationship_id']}, method: {r['creation_method']}, source_record: {r['source_record_id']})"
                for r in relationships[:50]
            ] or ["No relationships recorded."],
        ),
        (
            REPORT_SECTIONS[6],
            [
                f"- [{f['finding_id']}] {f['title']}: {f['summary']} "
                f"(entities: {f['supporting_entity_ids']}, relationships: {f['supporting_relationship_ids']}, "
                f"records: {f['source_record_ids']})"
                for f in verified_findings
            ] or ["No verified findings recorded for this investigation yet."],
        ),
        (
            REPORT_SECTIONS[7],
            [INDICATOR_DISCLAIMER] + (
                [
                    f"- [{a['anomaly_id']}] ({a['category']}, severity {a['severity']}): {a['reason']} "
                    f"(records: {a['supporting_source_record_ids']})"
                    for a in anomalies[:25]
                ] or ["No anomalies detected."]
            ),
        ),
        (
            REPORT_SECTIONS[8],
            [
                f"- {s['name']} ({s['entity_type']}, ID: {s['entity_id']}) appears in: {', '.join(s['investigations'])}"
                for s in shared
            ] or ["No cross-investigation shared entities found."],
        ),
        (
            REPORT_SECTIONS[9],
            [
                f"- {r['source_record_id']} | file: {r['filename']} | ref: {r['row_ref']} | "
                f"sha256: {r['sha256'][:16]}... | imported: {r['import_timestamp']}"
                for r in sr_rows[:40]
            ] or ["No supporting source records available."],
        ),
        (
            REPORT_SECTIONS[10],
            [
                f"Graph contains {G.number_of_nodes()} node(s), {G.number_of_edges()} edge(s), "
                f"and {len(comps)} connected component(s).",
                f"Largest connected component contains {len(comps[0]) if comps else 0} node(s).",
            ],
        ),
        (
            REPORT_SECTIONS[11],
            [
                f"- [{n['note_id']}] (UNVERIFIED analyst_note by {n['analyst_label']}, {n['created_at']}): {n['content']}"
                for n in notes
            ] or ["No analyst notes recorded."],
        ),
        (
            REPORT_SECTIONS[12],
            [
                f"- [{h['finding_id']}] {h['title']}: {h['summary']} "
                f"(Uncertainty: {h['uncertainty_notes'] or 'Not specified'}; "
                f"entities: {h['supporting_entity_ids']}, records: {h['source_record_ids']})"
                for h in ai_hypotheses
            ] or ["No AI hypotheses recorded for this investigation."],
        ),
        (
            REPORT_SECTIONS[13],
            [
                "This report uses focused analytical provenance and is NOT a legally certified chain-of-custody record.",
                "Anomaly outputs are statistical/structural indicators only and do not constitute proof of wrongdoing.",
                "AI hypotheses and analyst notes remain unverified until explicitly promoted by an analyst with supporting IDs.",
            ],
        ),
        (
            REPORT_SECTIONS[14],
            [
                f"This report captures {len(verified_findings)} verified finding(s) and {len(ai_hypotheses)} unverified "
                f"AI hypothesis(es) for investigation '{investigation['name']}'. Analysts should independently verify "
                "all cited source records before drawing formal conclusions."
            ],
        ),
    ]

    md_lines: list[str] = []
    for heading, lines in sections:
        md_lines.append(f"## {heading}")
        md_lines.append("")
        md_lines.extend(lines)
        md_lines.append("")
    markdown = "\n".join(md_lines).strip() + "\n"

    out_dir = Path(export_dir) if export_dir is not None else DEFAULT_REPORTS_DIR
    docx_path = _write_docx(out_dir / f"{report_id}.docx", final_title, sections)

    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO reports (
                report_id, project_id, investigation_id, title, question,
                content_markdown, export_path, analyst_label, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report_id,
                project_id,
                investigation_id,
                final_title,
                effective_question,
                markdown,
                str(docx_path),
                analyst_label,
                created_at,
            ),
        )
        log_event(
            project_id=project_id,
            investigation_id=investigation_id,
            event_type="report_generated",
            entity_id=report_id,
            analyst_label=analyst_label,
            details={"report_id": report_id, "title": final_title, "export_path": str(docx_path)},
            conn=conn,
        )

    return {
        "report_id": report_id,
        "project_id": project_id,
        "investigation_id": investigation_id,
        "title": final_title,
        "question": effective_question,
        "content_markdown": markdown,
        "export_path": str(docx_path),
        "sections": REPORT_SECTIONS,
        "created_at": created_at,
    }


def list_reports(
    project_id: str,
    *,
    investigation_id: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """List generated reports for a project or investigation, newest first."""
    with get_conn(db_path) as conn:
        if investigation_id:
            rows = conn.execute(
                "SELECT * FROM reports WHERE project_id = ? AND investigation_id = ? ORDER BY created_at DESC, rowid DESC",
                (project_id, investigation_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM reports WHERE project_id = ? ORDER BY created_at DESC, rowid DESC",
                (project_id,),
            ).fetchall()
    return [dict(r) for r in rows]
