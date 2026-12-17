"""Meow Meow — Streamlit entry point and presentation layer.

Presentation-only module: delegates all data, graph, anomaly, AI, provenance,
reporting, and audit logic to ``core/`` and ``ai/``.
"""

from __future__ import annotations

import html
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from ai.agent import (
    MAX_AGENT_STEPS,
    create_conversation,
    get_conversation_messages,
    list_conversations,
    run_agent,
)
from ai.compat_test import list_compat_results, run_compatibility_test
from ai.providers import (
    ProviderError,
    get_agent_compatible_models,
    list_provider_settings,
    list_usage_logs,
    set_active_provider,
    test_connectivity,
    update_provider_settings,
)
from core.anomalies import (
    INDICATOR_DISCLAIMER,
    build_shared_entity_report,
    detect_anomalies,
    find_cross_investigation_links,
    mark_anomaly_reviewed,
)
from core.audit import list_events
from core.db import init_db
from core.entities import (
    count_entities_by_type,
    extract_entities_and_relationships,
    get_entity,
    list_entities,
)
from core.graph import (
    DEFAULT_MAX_EDGES,
    DEFAULT_MAX_NODES,
    all_simple_paths,
    build_graph,
    build_plotly_figure,
    compute_centrality,
    connected_components,
    neighbors,
    shortest_path,
)
from core.ingestion import (
    STANDARD_ATTRIBUTES,
    list_imports,
)
from core.staging import (
    apply_mapping_template,
    clear_queue,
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
)
from core.investigations import (
    create_investigation,
    get_investigation,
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
from core.provenance import (
    add_analyst_note,
    get_entity_provenance,
    get_evidence_view,
    get_source_record,
    list_analyst_notes,
    list_findings,
    promote_hypothesis_to_verified,
)
from core.relationships import count_relationships_by_type, list_relationships
from core.reports import generate_report, list_reports
from core.resolution import (
    find_duplicate_candidates,
    get_rejected_pairs,
    list_active_merges,
    merge_entities,
    reject_suggestion,
    unmerge_entities,
)
from ui.theme import (
    EVENT_TYPE_LABELS,
    THEME,
    apply_plotly_theme,
    badge,
    empty_state,
    format_details_plain,
    format_event_type,
    format_ts,
    info_class_badge,
    inject_css,
    notice,
    page_header,
    section_title,
    short_hash,
    stat_card,
)

NAV_ITEMS = [
    "Projects",
    "Overview",
    "Data Ingestion",
    "Entity Resolution",
    "Graph Explorer",
    "Intelligence",
    "AI Investigator",
    "Administration",
]

st.set_page_config(
    page_title="Meow Meow",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Ensure SQLite schema exists on startup.
init_db()

# Preserve original session state keys.
if "active_page" not in st.session_state:
    st.session_state["active_page"] = "Projects"
if "selected_project_id" not in st.session_state:
    st.session_state["selected_project_id"] = None
if "selected_investigation_id" not in st.session_state:
    st.session_state["selected_investigation_id"] = None
if "project_view_mode" not in st.session_state:
    st.session_state["project_view_mode"] = "list"


def _goto(page: str, *, mode: str | None = None) -> None:
    st.session_state["active_page"] = page
    if mode is not None:
        st.session_state["project_view_mode"] = mode


def _render_top_ribbon() -> None:
    """Render the full-bleed ribbon with left-aligned nav items and 1280px inner edge."""
    has_project = bool(
        st.session_state.get("selected_project_id")
        and get_project(st.session_state["selected_project_id"]) is not None
    )
    always_enabled = {"Projects", "Administration"}

    with st.container(key="mm_ribbon"):
        cols = st.columns([1.4] + [1.0] * len(NAV_ITEMS))
        with cols[0]:
            st.markdown('<div class="mm-brand">Meow Meow</div>', unsafe_allow_html=True)
        for idx, label in enumerate(NAV_ITEMS):
            is_active = st.session_state["active_page"] == label
            is_disabled = (not has_project) and (label not in always_enabled)
            with cols[idx + 1]:
                if st.button(
                    label,
                    key=f"nav_{label}",
                    type="primary" if is_active else "secondary",
                    disabled=is_disabled,
                    help="Open a project first" if is_disabled else None,
                ):
                    st.session_state["active_page"] = label
                    if label == "Projects":
                        st.session_state["project_view_mode"] = "list"
                    st.rerun()


def _render_context_bar() -> None:
    """Render the white 44px breadcrumb + switchers bar; hidden on Projects landing list."""
    projects = list_projects()
    valid_project_ids = {p["project_id"] for p in projects}

    current_pid = st.session_state.get("selected_project_id")
    if current_pid not in valid_project_ids:
        current_pid = None
        st.session_state["selected_project_id"] = None
        st.session_state["selected_investigation_id"] = None

    on_projects_list = (
        st.session_state["active_page"] == "Projects"
        and st.session_state.get("project_view_mode") == "list"
    )
    if on_projects_list:
        return

    project = get_project(current_pid) if current_pid else None
    invs = list_investigations(current_pid) if current_pid else []
    valid_inv_ids = {i["investigation_id"] for i in invs}
    current_iid = st.session_state.get("selected_investigation_id")
    if current_iid not in valid_inv_ids:
        current_iid = None
        st.session_state["selected_investigation_id"] = None
    inv = get_investigation(current_iid) if current_iid else None

    crumb_parts = ["Projects"]
    if project:
        crumb_parts.append(html.escape(project["name"]))
    if inv:
        crumb_parts.append(html.escape(inv["name"]))
    if len(crumb_parts) == 1:
        crumb_html = f"<strong>{crumb_parts[0]}</strong>"
    else:
        head = " &rsaquo; ".join(crumb_parts[:-1])
        crumb_html = f"{head} &rsaquo; <strong>{crumb_parts[-1]}</strong>"

    with st.container(key="mm_context_bar"):
        if not project:
            st.markdown(f'<div class="mm-breadcrumb">{crumb_html}</div>', unsafe_allow_html=True)
            return

        c_crumb, c_proj, c_inv = st.columns([3.2, 1.8, 1.8])
        with c_crumb:
            st.markdown(f'<div class="mm-breadcrumb">{crumb_html}</div>', unsafe_allow_html=True)

        proj_options = [p["project_id"] for p in projects]
        proj_names = {p["project_id"]: p["name"] for p in projects}
        with c_proj:
            chosen_pid = st.selectbox(
                "Switch project",
                options=proj_options,
                index=proj_options.index(current_pid) if current_pid in proj_options else 0,
                format_func=lambda x: proj_names.get(x, x),
                label_visibility="collapsed",
                key="ctx_project_switcher",
            )
            if chosen_pid != current_pid:
                st.session_state["selected_project_id"] = chosen_pid
                st.session_state["selected_investigation_id"] = None
                st.rerun()

        with c_inv:
            if invs:
                inv_options = [None] + [i["investigation_id"] for i in invs]
                inv_names = {i["investigation_id"]: i["name"] for i in invs}
                chosen_iid = st.selectbox(
                    "Switch investigation",
                    options=inv_options,
                    index=inv_options.index(current_iid) if current_iid in inv_options else 0,
                    format_func=lambda x: "No investigation" if x is None else inv_names.get(x, x),
                    label_visibility="collapsed",
                    key="ctx_inv_switcher",
                )
                if chosen_iid != current_iid:
                    st.session_state["selected_investigation_id"] = chosen_iid
                    st.rerun()


def _require_project(page_name: str) -> str | None:
    """Guard pages requiring a selected project with an actionable empty state."""
    pid = st.session_state.get("selected_project_id")
    if not pid or get_project(pid) is None:
        empty_state(
            f"Select a project to open {page_name}",
            "Projects hold your imported files, entities, and investigations. Create or open a project first.",
            button=("Go to Projects", f"btn_goto_proj_{page_name}", lambda: _goto("Projects", mode="list")),
        )
        return None
    return pid


def _require_investigation(page_name: str) -> tuple[str | None, str | None]:
    """Guard pages requiring both a project and an investigation."""
    pid = _require_project(page_name)
    if pid is None:
        return None, None
    iid = st.session_state.get("selected_investigation_id")
    if not iid or get_investigation(iid) is None:
        empty_state(
            f"Select an investigation to open {page_name}",
            "Create or open an investigation inside your project so decisions stay isolated.",
            button=("Open Project Investigations", f"btn_goto_inv_{page_name}", lambda: _goto("Projects", mode="detail")),
        )
        return pid, None
    return pid, iid


# ---------------------------------------------------------------------------
# Projects & Investigations
# ---------------------------------------------------------------------------

def _render_create_card(label: str, key: str, on_create) -> None:
    """Render one fully clickable dashed light-grey tile with + icon and label inside."""
    with st.container(key=f"mm_create_tile_{key}"):
        if st.button(label, key=key, use_container_width=True):
            on_create()


def _render_project_card(project: dict[str, Any]) -> None:
    """Render an equal-height project card with Open and Rename buttons INSIDE the card."""
    pid = project["project_id"]
    inv_count = len(list_investigations(pid))
    inv_word = "investigation" if inv_count == 1 else "investigations"

    with st.container(key=f"proj_card_{pid}"):
        st.markdown(
            f"""
            <div>
                <div class="mm-card-title">{html.escape(project['name'])}</div>
                <div class="mm-card-meta">Created {html.escape(format_ts(project['created_at']))}</div>
                <div class="mm-card-meta">{inv_count} {inv_word}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        rename_flag_key = f"ui_renaming_proj_{pid}"
        if st.session_state.get(rename_flag_key):
            with st.form(f"form_rename_proj_{pid}"):
                new_name = st.text_input("Project name", value=project["name"], key=f"rename_input_proj_{pid}")
                s1, s2 = st.columns(2)
                with s1:
                    save_clicked = st.form_submit_button("Save", type="primary", use_container_width=True)
                with s2:
                    cancel_clicked = st.form_submit_button("Cancel", use_container_width=True)
                if save_clicked:
                    try:
                        rename_project(pid, new_name)
                        st.session_state[rename_flag_key] = False
                        st.toast(f"Renamed project to '{new_name.strip()}'.")
                        st.rerun()
                    except ValueError as exc:
                        notice("error", str(exc))
                if cancel_clicked:
                    st.session_state[rename_flag_key] = False
                    st.rerun()
        else:
            c1, c2 = st.columns(2)
            with c1:
                if st.button("Open", key=f"open_proj_{pid}", type="primary", use_container_width=True):
                    opened = open_project(pid)
                    st.session_state["selected_project_id"] = opened["project_id"]
                    st.session_state["selected_investigation_id"] = None
                    st.session_state["project_view_mode"] = "detail"
                    st.rerun()
            with c2:
                if st.button("Rename", key=f"btn_rename_proj_{pid}", use_container_width=True):
                    st.session_state[rename_flag_key] = True
                    st.rerun()


def _render_project_list_view() -> None:
    """Landing view displaying project cards and the create card."""
    page_header("Projects", "Select a project to inspect datasets, or create a new project.")
    projects = list_projects()

    def _create() -> None:
        proj = create_project()
        st.session_state["selected_project_id"] = proj["project_id"]
        st.session_state["selected_investigation_id"] = None
        st.toast(f"Created '{proj['name']}'.")
        st.rerun()

    cols = st.columns(3)
    with cols[0]:
        _render_create_card("Create new project", "btn_create_project", _create)

    for idx, project in enumerate(projects, start=1):
        with cols[idx % 3]:
            _render_project_card(project)


def _render_investigation_card(inv: dict[str, Any]) -> None:
    """Render an equal-height investigation card with buttons INSIDE the card boundary."""
    iid = inv["investigation_id"]
    is_selected = st.session_state.get("selected_investigation_id") == iid
    active_badge = f" &nbsp; {badge('Active', 'active')}" if is_selected else ""

    with st.container(key=f"inv_card_{iid}"):
        st.markdown(
            f"""
            <div>
                <div class="mm-card-title">{html.escape(inv['name'])}{active_badge}</div>
                <div class="mm-card-meta">Created {html.escape(format_ts(inv['created_at']))}</div>
                <div class="mm-card-meta">Isolated entity-merge workspace</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        rename_flag_key = f"ui_renaming_inv_{iid}"
        if st.session_state.get(rename_flag_key):
            with st.form(f"form_rename_inv_{iid}"):
                new_name = st.text_input("Investigation name", value=inv["name"], key=f"rename_input_inv_{iid}")
                s1, s2 = st.columns(2)
                with s1:
                    save_clicked = st.form_submit_button("Save", type="primary", use_container_width=True)
                with s2:
                    cancel_clicked = st.form_submit_button("Cancel", use_container_width=True)
                if save_clicked:
                    try:
                        rename_investigation(iid, new_name)
                        st.session_state[rename_flag_key] = False
                        st.toast(f"Renamed investigation to '{new_name.strip()}'.")
                        st.rerun()
                    except ValueError as exc:
                        notice("error", str(exc))
                if cancel_clicked:
                    st.session_state[rename_flag_key] = False
                    st.rerun()
        else:
            c1, c2 = st.columns(2)
            with c1:
                if st.button("Open", key=f"open_inv_{iid}", type="primary", use_container_width=True):
                    opened = open_investigation(iid)
                    st.session_state["selected_investigation_id"] = opened["investigation_id"]
                    st.session_state["active_page"] = "Overview"
                    st.rerun()
            with c2:
                if st.button("Rename", key=f"btn_rename_inv_{iid}", use_container_width=True):
                    st.session_state[rename_flag_key] = True
                    st.rerun()


def _render_project_detail_view(project: dict[str, Any]) -> None:
    """Show investigation cards inside an opened project."""
    pid = project["project_id"]
    top_l, top_r = st.columns([4, 1])
    with top_l:
        page_header(
            f"{project['name']} — Investigations",
            f"Created {format_ts(project['created_at'])} · Each investigation keeps its own merges, notes, and findings.",
        )
    with top_r:
        st.write("")
        if st.button("Back to Projects", key="btn_back_projects", use_container_width=True):
            st.session_state["project_view_mode"] = "list"
            st.rerun()

    def _create_inv() -> None:
        inv = create_investigation(pid)
        st.session_state["selected_investigation_id"] = inv["investigation_id"]
        st.toast(f"Created '{inv['name']}'.")
        st.rerun()

    investigations = list_investigations(pid)
    cols = st.columns(3)
    with cols[0]:
        _render_create_card("Create new investigation", "btn_create_inv", _create_inv)

    for idx, inv in enumerate(investigations, start=1):
        with cols[idx % 3]:
            _render_investigation_card(inv)

    with st.expander("Technical details", expanded=False):
        st.write(f"**Project ID:** `{pid}`")
        st.write(f"**Created (ISO):** `{project['created_at']}`")


def _render_projects_page() -> None:
    """Route between the Projects landing grid and opened project detail view."""
    pid = st.session_state.get("selected_project_id")
    if st.session_state.get("project_view_mode") == "detail" and pid:
        project = get_project(pid)
        if project:
            _render_project_detail_view(project)
            return
        st.session_state["project_view_mode"] = "list"
    _render_project_list_view()


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------

def _render_getting_started(pid: str, iid: str | None, *, has_imports: bool, has_entities: bool) -> None:
    """Render the 6-step Getting started checklist for empty/new projects."""
    section_title("Getting started")
    has_merges = bool(list_active_merges(iid)) if iid else False
    has_ai_compat = bool(get_agent_compatible_models())
    steps = [
        ("1. Import data", "Upload CSV or JSON datasets", has_imports, "Go to Data Ingestion", "Data Ingestion"),
        ("2. Extract entities", "Convert records into entities & links", has_entities, "Go to Data Ingestion", "Data Ingestion"),
        ("3. Resolve duplicates", "Review potential duplicate people", has_merges, "Go to Entity Resolution", "Entity Resolution"),
        ("4. Explore graph", "Inspect connections and shortest paths", has_entities, "Go to Graph Explorer", "Graph Explorer"),
        ("5. Run analysis", "Scan for unusual patterns & shared entities", has_entities, "Go to Intelligence", "Intelligence"),
        ("6. Ask the AI", "Run a tool-grounded investigation", has_ai_compat, "Go to AI Investigator", "AI Investigator"),
    ]
    for idx, (title, desc, done, btn_label, target_page) in enumerate(steps):
        c1, c2, c3 = st.columns([3, 1.1, 1.6])
        with c1:
            st.markdown(f"**{title}** — {desc}")
        with c2:
            status_badge = badge("Done", "configured") if done else badge("Not done", "neutral")
            st.markdown(status_badge, unsafe_allow_html=True)
        with c3:
            if st.button(btn_label, key=f"gs_btn_{idx}", use_container_width=True):
                _goto(target_page)
                st.rerun()


def _render_overview_page() -> None:
    """Overview page: 3 stat cards, Getting started checklist, entities table, detail panel."""
    page_header("Overview", "Summary of imported evidence, extracted entities, and relationships.")
    pid = _require_project("Overview")
    if pid is None:
        return
    iid = st.session_state.get("selected_investigation_id")

    ent_counts = count_entities_by_type(pid)
    rel_counts = count_relationships_by_type(pid)
    imports = list_imports(pid)
    total_ent = sum(ent_counts.values())
    total_rel = sum(rel_counts.values())

    s1, s2, s3 = st.columns(3)
    with s1:
        stat_card("Entities", total_ent, f"{len(ent_counts)} entity type(s)" if ent_counts else "Extract after import")
    with s2:
        stat_card("Relationships", total_rel, f"{len(rel_counts)} relationship type(s)" if rel_counts else "No links yet")
    with s3:
        stat_card("Imported Files", len(imports), f"Last: {format_ts(imports[0]['import_timestamp'])}" if imports else "No files yet")

    if not imports or total_ent == 0:
        _render_getting_started(pid, iid, has_imports=bool(imports), has_entities=total_ent > 0)
        return

    section_title("Entities")
    f_l, f_r = st.columns([2.5, 1])
    with f_l:
        search_q = st.text_input("Search entities", placeholder="Search by name or attribute...", key="overview_entity_search")
    with f_r:
        selected_type = st.selectbox("Filter by type", ["All"] + list(ent_counts.keys()), key="overview_entity_type")

    entities = list_entities(pid, entity_type=selected_type, search=search_q)
    if not entities:
        empty_state("No matching entities", "Try clearing your search or choosing a different entity type.")
        return

    table_rows = [
        {
            "Name": e["name"],
            "Type": e["entity_type"],
            "Source File": e["filename"] or "—",
            "Classification": e["information_class"].replace("_", " ").title(),
            "Added": format_ts(e["created_at"]),
        }
        for e in entities
    ]
    st.dataframe(table_rows, use_container_width=True, hide_index=True)

    section_title("Entity details")
    label_map = {f"{e['name']} ({e['entity_type']})": e["entity_id"] for e in entities}
    chosen_label = st.selectbox("Select an entity to inspect", list(label_map.keys()), key="overview_entity_pick")
    chosen_id = label_map[chosen_label]
    detail = get_entity(chosen_id)
    if not detail:
        return

    st.markdown(
        f"**{html.escape(detail['name'])}** &nbsp; {badge(detail['entity_type'], 'neutral')} "
        f"{info_class_badge(detail['information_class'])}",
        unsafe_allow_html=True,
    )
    d1, d2 = st.columns(2)
    with d1:
        st.markdown("**Attributes**")
        clean_attrs = {k: v for k, v in detail["attributes"].items() if not k.startswith("_") and v not in (None, "")}
        if clean_attrs:
            attr_rows = [{"Field": k.replace("_", " ").title(), "Value": str(v)} for k, v in clean_attrs.items()]
            st.dataframe(attr_rows, use_container_width=True, hide_index=True)
        else:
            st.caption("No additional attributes recorded.")
    with d2:
        st.markdown("**Connected relationships**")
        rels = list_relationships(pid, entity_id=chosen_id)
        if not rels:
            st.caption("No relationships linked to this entity.")
        else:
            st.dataframe(
                [
                    {
                        "From": r["source_name"],
                        "Link": r["relationship_type"].replace("_", " "),
                        "To": r["target_name"],
                        "Origin": r["creation_method"].title(),
                        "Time": format_ts(r["event_timestamp"]) if r["event_timestamp"] else "—",
                    }
                    for r in rels
                ],
                use_container_width=True,
                hide_index=True,
            )

    st.markdown(f"**Analyst notes** &nbsp; {info_class_badge('analyst_note')}", unsafe_allow_html=True)
    notes = list_analyst_notes(pid, investigation_id=iid, entity_id=chosen_id)
    if notes:
        for n in notes:
            st.markdown(
                f"- **{html.escape(n['analyst_label'])}** ({format_ts(n['created_at'])}): {html.escape(n['content'])}"
            )
    else:
        st.caption("No analyst notes on this entity yet.")

    if iid:
        with st.form(f"note_form_{chosen_id}"):
            note_text = st.text_area("Add a note (saved as unverified Analyst Note)")
            note_author = st.text_input("Analyst label", value="analyst")
            if st.form_submit_button("Save Analyst Note", type="primary"):
                try:
                    add_analyst_note(pid, iid, note_text, entity_id=chosen_id, analyst_label=note_author)
                    st.toast("Analyst note saved.")
                    st.rerun()
                except ValueError as exc:
                    notice("error", str(exc))

    with st.expander("Technical details & Evidence Viewer", expanded=False):
        st.write(f"**Entity ID:** `{chosen_id}`")
        prov_rows = get_entity_provenance(chosen_id)
        if prov_rows:
            st.markdown("**Linked source records**")
            st.dataframe(
                [
                    {
                        "Record ID": p["source_record_id"],
                        "File": p["filename"],
                        "Row": p["row_ref"],
                        "SHA-256": short_hash(p["sha256"]),
                        "Imported": format_ts(p["import_timestamp"]),
                    }
                    for p in prov_rows
                ],
                use_container_width=True,
                hide_index=True,
            )
        ref_type = st.selectbox("Reference type", ["entity", "relationship", "source_record", "finding"], key="ev_ref_type")
        ref_id = st.text_input("Reference ID", value=chosen_id if ref_type == "entity" else "", key="ev_ref_id")
        if st.button("Inspect Evidence", key="btn_ev_inspect") and ref_id.strip():
            ev = get_evidence_view(ref_type, ref_id.strip())
            if not ev["found"]:
                notice("warning", "No evidence record found for that reference.")
            else:
                for sr in ev["source_records"]:
                    st.markdown(
                        f"**{sr['source_record_id']}** · File: `{sr['filename']}` · "
                        f"Row: `{sr['row_ref']}` · SHA-256: `{sr['sha256']}` · "
                        f"Imported: {format_ts(sr['import_timestamp'])} &nbsp; {info_class_badge(sr['information_class'])}",
                        unsafe_allow_html=True,
                    )
                    st.json(sr["raw"])
                if ev["transformation_history"]:
                    st.markdown("**Transformation history**")
                    st.json(ev["transformation_history"])


# ---------------------------------------------------------------------------
# Data Ingestion
# ---------------------------------------------------------------------------

def _format_size(num_bytes: int) -> str:
    """Format byte size cleanly for queue cards."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


@st.dialog("Clear staging queue")
def _confirm_clear_queue_dialog(project_id: str, investigation_id: str | None, count: int) -> None:
    """Confirmation dialog before deleting all staged files from the queue."""
    st.write(f"Are you sure you want to remove all **{count}** staged file(s) from the queue? This cannot be undone.")
    c1, c2 = st.columns(2)
    with c1:
        if st.button("Yes, Clear Queue", key="dlg_confirm_clear", type="primary", use_container_width=True):
            clear_queue(project_id, investigation_id=investigation_id)
            st.toast(f"Cleared {count} file(s) from the queue.")
            st.rerun()
    with c2:
        if st.button("Cancel", key="dlg_cancel_clear", use_container_width=True):
            st.rerun()


def _stage_uploader_callback(project_id: str, investigation_id: str | None, uploader_key: str) -> None:
    """on_change callback: stage uploaded bytes to disk immediately and rotate key."""
    files = st.session_state.get(uploader_key) or []
    if not files:
        return
    items = [(f.name, f.getvalue()) for f in files]
    res = stage_files(project_id, items, investigation_id=investigation_id)
    st.session_state["ui_last_stage_feedback"] = res
    st.session_state["ui_uploader_nonce"] = int(st.session_state.get("ui_uploader_nonce", 0)) + 1


def _render_data_ingestion_page() -> None:
    """Data Ingestion page: persistent multi-file staging queue + 5-step flow."""
    import json as _json

    page_header(
        "Data Ingestion",
        "Stage multiple CSV or JSON files, map and validate independently, then import into the project.",
    )
    pid = _require_project("Data Ingestion")
    if pid is None:
        return
    iid = st.session_state.get("selected_investigation_id")

    # Reconcile disk vs DB on page load
    rec_info = reconcile_staging(pid)
    if rec_info["missing_upload_ids"]:
        notice("warning", f"{len(rec_info['missing_upload_ids'])} staged file(s) were missing on disk and marked Failed.")

    is_busy = bool(st.session_state.get("ui_import_running", False))

    # 1. Upload dataset
    section_title("1. Upload datasets")
    nonce = int(st.session_state.get("ui_uploader_nonce", 0))
    uploader_key = f"ingestion_uploader_{nonce}"
    st.file_uploader(
        "Choose one or more CSV or JSON files (up to 200 MB each)",
        type=["csv", "json"],
        accept_multiple_files=True,
        disabled=is_busy,
        key=uploader_key,
        on_change=_stage_uploader_callback,
        args=(pid, iid, uploader_key),
    )

    feedback = st.session_state.pop("ui_last_stage_feedback", None)
    if feedback:
        if feedback.get("staged"):
            notice("success", f"Staged {len(feedback['staged'])} file(s) into the persistent queue.")
        if feedback.get("skipped"):
            reasons = "; ".join(f"{s['filename']} ({s['reason']})" for s in feedback["skipped"])
            notice("warning", f"Skipped {len(feedback['skipped'])} file(s): {reasons}")

    # Queue summary chips
    queue = list_pending_uploads(pid, include_imported=False)
    total_q = len(queue)
    validated_q = sum(1 for q in queue if q["status"] == "Validated")
    attention_q = sum(1 for q in queue if q["status"] in ("Failed", "Pending"))

    st.markdown(
        f"""
        <div class="mm-chip-row">
            <span class="mm-chip">Files in queue: <strong>{total_q}</strong></span>
            <span class="mm-chip">Validated: <strong>{validated_q}</strong></span>
            <span class="mm-chip">Need attention: <strong>{attention_q}</strong></span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 2-4. Per-file Queue Cards (Preview, Column Mapping, Validation, Import)
    if not queue:
        empty_state(
            "Staging queue is empty",
            "Select one or more CSV or JSON files above to preview, map columns, and validate before importing.",
        )
    else:
        for item in queue:
            uid = item["upload_id"]
            status = item["status"]
            status_kind = status.lower()
            prev = preview_staged_file(uid, max_preview=10)
            val_data = _json.loads(item["validation_json"] or "{}")
            cur_mapping = _json.loads(item["mapping_json"] or "{}")

            # Header row above/with expander
            c_exp, c_rm = st.columns([6.2, 1.1])
            with c_rm:
                if st.button("Remove", key=f"rm_{uid}", disabled=is_busy, use_container_width=True):
                    remove_staged_file(uid)
                    st.toast(f"Removed {item['filename']} from queue.")
                    st.rerun()

            with c_exp:
                exp_label = (
                    f"{item['filename']}  ·  {item['file_type']}  ·  "
                    f"{_format_size(item['file_size'])}  ·  {status}"
                )
                with st.expander(exp_label, expanded=(status == "Failed")):
                    st.markdown(
                        f"{badge(item['file_type'], 'neutral')} "
                        f"{badge(status, status_kind)} "
                        f"&nbsp; **Size:** {_format_size(item['file_size'])} "
                        f"&nbsp; **Records:** {prev['row_count']}",
                        unsafe_allow_html=True,
                    )
                    if item["error_message"]:
                        notice("error", item["error_message"])

                    tab_prev, tab_map, tab_val = st.tabs(["Preview", "Column Mapping", "Validation"])

                    with tab_prev:
                        if prev["error"]:
                            notice("error", f"Parse error: {prev['error']}")
                        else:
                            st.caption(
                                f"**{prev['filename']}** ({prev['file_type']}) · "
                                f"**{prev['row_count']}** record(s) · Columns: {', '.join(prev['columns'])}"
                            )
                            st.dataframe(prev["preview"], use_container_width=True, hide_index=True)

                    with tab_map:
                        if prev["error"]:
                            st.caption("Fix the parse error before mapping columns.")
                        else:
                            # Optional mapping templates
                            templates = list_mapping_templates(file_type=item["file_type"], columns=prev["columns"])
                            if templates:
                                tc1, tc2 = st.columns([3, 1.3])
                                tpl_opts = {f"{t['name']} ({t['file_type']})": t["template_id"] for t in templates}
                                with tc1:
                                    picked_tpl = st.selectbox(
                                        "Apply saved template (overlapping columns)",
                                        list(tpl_opts.keys()),
                                        key=f"tpl_pick_{uid}",
                                        disabled=is_busy,
                                    )
                                with tc2:
                                    st.write("")
                                    if st.button("Apply template", key=f"tpl_apply_{uid}", disabled=is_busy, use_container_width=True):
                                        apply_mapping_template(uid, tpl_opts[picked_tpl])
                                        st.toast("Applied mapping template.")
                                        st.rerun()

                            new_map: dict[str, str] = {}
                            mcols = st.columns(2)
                            for cidx, col_name in enumerate(prev["columns"]):
                                cur_val = cur_mapping.get(col_name, STANDARD_ATTRIBUTES[0])
                                cur_idx = STANDARD_ATTRIBUTES.index(cur_val) if cur_val in STANDARD_ATTRIBUTES else 0
                                with mcols[cidx % 2]:
                                    new_map[col_name] = st.selectbox(
                                        f"Column: {col_name}",
                                        STANDARD_ATTRIBUTES,
                                        index=cur_idx,
                                        key=f"map_{uid}_{col_name}",
                                        disabled=is_busy,
                                    )

                            mc1, mc2 = st.columns([1.5, 2.5])
                            with mc1:
                                if st.button("Save & Revalidate", key=f"save_map_{uid}", type="primary", disabled=is_busy, use_container_width=True):
                                    update_mapping(uid, new_map)
                                    st.toast(f"Updated mapping for {item['filename']}.")
                                    st.rerun()
                            with mc2:
                                with st.popover("Save mapping as template", use_container_width=True):
                                    tpl_name = st.text_input("Template name", key=f"tpl_name_{uid}")
                                    if st.button("Save template", key=f"tpl_save_btn_{uid}", type="primary"):
                                        try:
                                            save_mapping_template(tpl_name, item["file_type"], new_map)
                                            st.toast(f"Saved template '{tpl_name.strip()}'.")
                                            st.rerun()
                                        except ValueError as exc:
                                            notice("error", str(exc))

                    with tab_val:
                        v_valid = val_data.get("valid_count", 0)
                        v_inv = val_data.get("invalid_count", 0)
                        v_warn = val_data.get("warning_count", 0)
                        st.markdown(
                            f"{badge(f'Valid: {v_valid}', 'validated')} "
                            f"{badge(f'Invalid: {v_inv}', 'failed' if v_inv else 'neutral')} "
                            f"{badge(f'Warnings: {v_warn}', 'pending' if v_warn else 'neutral')}",
                            unsafe_allow_html=True,
                        )
                        issues = val_data.get("issues", [])
                        if not issues:
                            notice("success", "No errors or warnings found.")
                        else:
                            st.dataframe(issues, use_container_width=True, hide_index=True)
                            csv_buf = pd.DataFrame(issues).to_csv(index=False).encode("utf-8")
                            st.download_button(
                                "Download issues as CSV",
                                data=csv_buf,
                                file_name=f"{Path(item['filename']).stem}_issues.csv",
                                mime="text/csv",
                                key=f"dl_issues_{uid}",
                            )

                    # Individual import / retry button
                    if status == "Validated":
                        if st.button("Import Individual File", key=f"imp_one_{uid}", type="primary", disabled=is_busy):
                            st.session_state["ui_import_running"] = True
                            try:
                                res = import_staged_upload(uid, analyst_label=st.session_state.get("ingest_analyst_label", "analyst"))
                            finally:
                                st.session_state["ui_import_running"] = False
                            st.session_state["ui_import_summary"] = [res]
                            st.rerun()
                    elif status == "Failed" and not prev["error"] and val_data.get("valid"):
                        if st.button("Retry Import", key=f"retry_{uid}", disabled=is_busy):
                            res = import_staged_upload(uid, analyst_label=st.session_state.get("ingest_analyst_label", "analyst"))
                            st.session_state["ui_import_summary"] = [res]
                            st.rerun()

        # Footer controls for Import All & Clear Queue
        section_title("4. Import queued files")
        meta_l, meta_r = st.columns(2)
        with meta_l:
            source_system = st.text_input("Source system (optional)", key="ingest_source_system", disabled=is_busy)
        with meta_r:
            analyst_label = st.text_input("Analyst label", value="analyst", key="ingest_analyst_label", disabled=is_busy)

        fc1, fc2, _ = st.columns([1.8, 1.4, 3])
        with fc1:
            if st.button(
                f"Import All Valid Files ({validated_q})",
                key="btn_import_all_valid",
                type="primary",
                disabled=is_busy or validated_q == 0,
                use_container_width=True,
            ):
                st.session_state["ui_import_running"] = True
                prog = st.progress(0.0, text="Starting sequential import...")

                def _on_prog(idx: int, total: int, fname: str) -> None:
                    prog.progress(idx / max(total, 1), text=f"Processing {fname} ({idx}/{total})...")

                try:
                    summary_rows = import_all_valid(
                        pid,
                        source_system=source_system,
                        analyst_label=analyst_label,
                        progress_cb=_on_prog,
                    )
                finally:
                    st.session_state["ui_import_running"] = False
                st.session_state["ui_import_summary"] = summary_rows
                st.toast("Batch import finished.")
                st.rerun()
        with fc2:
            if st.button("Clear Queue", key="btn_clear_queue", disabled=is_busy, use_container_width=True):
                _confirm_clear_queue_dialog(pid, iid, total_q)

    last_summary = st.session_state.get("ui_import_summary")
    if last_summary:
        section_title("Last import run summary")
        st.dataframe(
            [
                {
                    "File": r["filename"],
                    "Outcome": r["outcome"],
                    "Records Imported": r["records_imported"],
                    "Reason": r["reason"],
                }
                for r in last_summary
            ],
            use_container_width=True,
            hide_index=True,
        )

    # 5. Extract entities & import history
    section_title("5. Extract entities & import history")
    imports = list_imports(pid)
    if not imports:
        empty_state(
            "No files imported yet",
            "Stage and import CSV or JSON files above to build your evidence base.",
        )
        return

    if st.button("Extract Entities & Relationships", key="btn_extract_all", type="primary", disabled=is_busy):
        with st.spinner("Extracting entities and relationships from imported records..."):
            summary = extract_entities_and_relationships(
                pid,
                investigation_id=iid,
                analyst_label=st.session_state.get("ingest_analyst_label", "analyst"),
            )
        st.toast(f"Extracted {summary['total_entities']} entities and {summary['total_relationships']} relationships.")
        notice(
            "success",
            f"Processed {summary['records_processed']} source record(s): "
            f"{summary['total_entities']} entities and {summary['total_relationships']} relationships ready.",
        )

    history_rows = [
        {
            "File": i["filename"],
            "Type": i["file_format"].upper(),
            "Records": i["row_count"],
            "Imported at": format_ts(i["import_timestamp"]),
            "SHA-256": short_hash(i["sha256"]),
        }
        for i in imports
    ]
    st.dataframe(history_rows, use_container_width=True, hide_index=True)

    with st.expander("Technical details — full file hashes", expanded=False):
        st.dataframe(
            [{"File": i["filename"], "Full SHA-256": i["sha256"], "Analyst": i["analyst_label"]} for i in imports],
            use_container_width=True,
            hide_index=True,
        )


# ---------------------------------------------------------------------------
# Entity Resolution
# ---------------------------------------------------------------------------

def _render_entity_resolution_page() -> None:
    """Entity Resolution page with #F2F4F6 suggestion cards and investigation-scoped merges."""
    page_header("Entity Resolution", "Review possible duplicate entities and merge them safely.")
    pid, iid = _require_investigation("Entity Resolution")
    if pid is None or iid is None:
        return

    inv = get_investigation(iid)
    notice("info", f"Merges only affect this investigation ({inv['name']}). Other investigations and original records are never changed.")

    min_score = st.slider(
        "Minimum match score (0–100)",
        min_value=40,
        max_value=95,
        value=60,
        step=5,
        help="Higher values show only stronger duplicate candidates.",
        key="res_min_score",
    )
    suggestions = find_duplicate_candidates(iid, min_score=float(min_score))
    rejected = get_rejected_pairs(iid)
    active_merges = list_active_merges(iid)

    section_title(f"Suggested duplicate pairs ({len(suggestions)})")
    if rejected:
        st.caption(f"{len(rejected)} suggestion(s) previously rejected in this investigation.")

    if not suggestions:
        empty_state(
            "No pending duplicate suggestions",
            "Lower the minimum match score above, or import more datasets in Data Ingestion.",
            button=("Go to Data Ingestion", "btn_res_goto_ingest", lambda: _goto("Data Ingestion")),
        )
    else:
        for idx, sug in enumerate(suggestions):
            a = sug["entity_a"]
            b = sug["entity_b"]
            pk = sug["pair_key"]
            score_kind = "high" if sug["score"] >= 85 else ("medium" if sug["score"] >= 70 else "low")
            tags_html = "".join(
                badge(attr.replace("_", " ").title(), "neutral")
                for attr in (sug.get("matched_attributes") or [])
            )
            with st.container(key=f"res_card_{idx}"):
                h_l, h_r = st.columns([4, 1])
                with h_l:
                    st.markdown(
                        f"**{html.escape(a['name'])}** &nbsp;↔&nbsp; **{html.escape(b['name'])}** "
                        f"&nbsp; {badge(sug['entity_type'], 'neutral')} {tags_html}",
                        unsafe_allow_html=True,
                    )
                with h_r:
                    st.markdown(
                        f'<div style="text-align:right;">{badge(f"Score {sug["score"]:.0f}%", score_kind)}</div>',
                        unsafe_allow_html=True,
                    )
                st.caption(f"Why suggested: {sug['rationale']}")

                col_a, col_b = st.columns(2)
                for col, ent in ((col_a, a), (col_b, b)):
                    with col:
                        attrs = {k: v for k, v in ent["attributes"].items() if not k.startswith("_") and v not in (None, "")}
                        st.markdown(f"**{html.escape(ent['name'])}**")
                        if attrs:
                            rows = [{"Attribute": k.replace("_", " ").title(), "Value": str(v)} for k, v in attrs.items()]
                            st.dataframe(rows, use_container_width=True, hide_index=True)

                b1, b2, _ = st.columns([1.2, 1.2, 4])
                with b1:
                    if st.button("Accept", key=f"accept_{pk}", type="primary", use_container_width=True):
                        merge_entities(iid, [a["entity_id"], b["entity_id"]])
                        st.toast(f"Merged {a['name']} and {b['name']}.")
                        st.rerun()
                with b2:
                    if st.button("Reject", key=f"reject_{pk}", use_container_width=True):
                        reject_suggestion(iid, a["entity_id"], b["entity_id"])
                        st.toast("Suggestion rejected for this investigation.")
                        st.rerun()

                with st.expander("Technical details", expanded=False):
                    st.write(f"Entity A ID: `{a['entity_id']}` · Entity B ID: `{b['entity_id']}`")

    section_title(f"Active merges ({len(active_merges)})")
    if not active_merges:
        st.caption("No active merges in this investigation yet.")
    else:
        for m in active_merges:
            mid = m["merged_entity_id"]
            member_names = ", ".join(x["name"] for x in m["members"])
            c_l, c_r = st.columns([5, 1.2])
            with c_l:
                st.markdown(
                    f"""
                    <div class="mm-card" style="min-height:auto;">
                        <div class="mm-card-title">{html.escape(m['display_name'])}</div>
                        <div class="mm-card-meta">Combined: {html.escape(member_names)} · {len(m['source_record_ids'])} source record(s) preserved</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            with c_r:
                st.write("")
                if st.button("Unmerge", key=f"unmerge_{mid}", use_container_width=True):
                    unmerge_entities(iid, mid)
                    st.toast("Merge reversed. Original entities restored.")
                    st.rerun()


# ---------------------------------------------------------------------------
# Graph Explorer
# ---------------------------------------------------------------------------

def _render_graph_explorer_page() -> None:
    """Graph Explorer with tidy filters panel, stat chips, 2/3 canvas + 1/3 details, and tabs."""
    page_header("Graph Explorer", "Explore connected entities, filter links, and trace paths.")
    pid = _require_project("Graph Explorer")
    if pid is None:
        return
    iid = st.session_state.get("selected_investigation_id")

    ent_counts = count_entities_by_type(pid)
    rel_counts = count_relationships_by_type(pid)
    if not ent_counts:
        empty_state(
            "No graph data yet",
            "Import a CSV or JSON file and extract entities before exploring relationships.",
            button=("Go to Data Ingestion", "btn_graph_goto_ingest", lambda: _goto("Data Ingestion")),
        )
        return

    with st.container(key="mm_graph_filters"):
        st.markdown("**Filters**")
        r1c1, r1c2, r1c3, r1c4 = st.columns([1.4, 1.1, 1.1, 2.4])
        with r1c1:
            direction = st.selectbox("Direction", ["both", "outgoing", "incoming"], key="graph_direction")
        with r1c2:
            max_nodes = st.number_input("Max nodes", min_value=5, max_value=5000, value=DEFAULT_MAX_NODES, step=50)
        with r1c3:
            max_edges = st.number_input("Max edges", min_value=5, max_value=20000, value=DEFAULT_MAX_EDGES, step=100)
        with r1c4:
            project_wide = st.toggle(
                "Cross-investigation view",
                value=(iid is None),
                disabled=(iid is None),
                key="graph_project_wide",
            )
            st.caption("Off: applies merges for the active investigation. On: shows all raw project entities.")

        r2c1, r2c2, r2c3 = st.columns([2, 2, 2])
        with r2c1:
            search_q = st.text_input("Search", placeholder="Filter node by name...", key="graph_search")
        with r2c2:
            sel_etypes = st.multiselect("Entity types", list(ent_counts.keys()), key="graph_etypes")
        with r2c3:
            sel_rtypes = st.multiselect("Relationship types", list(rel_counts.keys()), key="graph_rtypes")

    G, meta = build_graph(
        pid,
        investigation_id=iid,
        project_wide=project_wide,
        entity_types=sel_etypes or None,
        relationship_types=sel_rtypes or None,
        max_nodes=int(max_nodes),
        max_edges=int(max_edges),
    )
    for warn in meta["warnings"]:
        notice("warning", warn)

    comp_count = len(connected_components(G))
    st.markdown(
        f"""
        <div class="mm-chip-row">
            <span class="mm-chip">Nodes: <strong>{meta['node_count']}</strong></span>
            <span class="mm-chip">Edges: <strong>{meta['edge_count']}</strong></span>
            <span class="mm-chip">Components: <strong>{comp_count}</strong></span>
            <span class="mm-chip">Active merges: <strong>{meta['applied_merges_count']}</strong></span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if G.number_of_nodes() == 0:
        empty_state("No nodes match these filters", "Broaden your entity or relationship filters above.")
        return

    all_nodes_sorted = sorted(
        G.nodes(data=True),
        key=lambda item: (item[1].get("entity_type", ""), item[1].get("name", item[0])),
    )
    if search_q.strip():
        needle = search_q.strip().lower()
        matching_nodes = [
            (nid, d) for nid, d in all_nodes_sorted
            if needle in nid.lower() or needle in d.get("name", "").lower()
        ]
    else:
        matching_nodes = all_nodes_sorted

    node_labels = {
        f"{d.get('name', nid)} ({d.get('entity_type', '')})": nid
        for nid, d in (matching_nodes or all_nodes_sorted)
    }

    vis_key = "graph_visible_nodes"
    if vis_key not in st.session_state:
        st.session_state[vis_key] = None
    visible_nodes: set[str] | None = st.session_state[vis_key]
    if visible_nodes is not None:
        visible_nodes = {n for n in visible_nodes if n in G}
        st.session_state[vis_key] = visible_nodes or None

    ec1, ec2, ec3, ec4 = st.columns([3, 1.5, 1, 1])
    with ec1:
        selected_label = st.selectbox("Selected node", list(node_labels.keys()), key="graph_selected_node")
        selected_id = node_labels[selected_label]
    with ec2:
        expand_depth = st.slider("Expand depth", min_value=1, max_value=12, value=2, key="graph_expand_depth")
    with ec3:
        st.write("")
        if st.button("Expand", key="btn_graph_expand", type="primary", use_container_width=True):
            sub = neighbors(G, selected_id, depth=expand_depth, direction=direction)
            current = set(st.session_state[vis_key] or [])
            current.update(sub["nodes"])
            st.session_state[vis_key] = current
            st.rerun()
    with ec4:
        st.write("")
        if st.button("Show All", key="btn_graph_reset", use_container_width=True):
            st.session_state[vis_key] = None
            st.session_state.pop("graph_highlight_path", None)
            st.rerun()

    canvas_col, detail_col = st.columns([2, 1])
    with canvas_col:
        with st.container(key="mm_graph_canvas"):
            fig = build_plotly_figure(
                G,
                visible_nodes=st.session_state.get(vis_key),
                highlight_path=st.session_state.get("graph_highlight_path"),
            )
            apply_plotly_theme(fig, is_graph=True)
            fig.update_layout(height=600)
            st.plotly_chart(fig, use_container_width=True)

    with detail_col:
        with st.container(key="mm_graph_detail"):
            st.markdown("**Selected entity**")
            ndata = dict(G.nodes[selected_id])
            st.markdown(
                f"{html.escape(ndata.get('name', selected_id))} &nbsp; {badge(ndata.get('entity_type', ''), 'neutral')}",
                unsafe_allow_html=True,
            )
            if ndata.get("is_merged"):
                st.caption("Merged entity scoped to the active investigation.")
            attrs = {k: v for k, v in (ndata.get("attributes") or {}).items() if not k.startswith("_") and v not in (None, "")}
            if attrs:
                st.dataframe(
                    [{"Field": k.replace("_", " ").title(), "Value": str(v)} for k, v in attrs.items()],
                    use_container_width=True,
                    hide_index=True,
                )

            st.markdown("**Connected links**")
            nb = neighbors(G, selected_id, depth=1, direction=direction)
            if not nb["edges"]:
                st.caption("No links for this direction.")
            else:
                st.dataframe(
                    [
                        {
                            "From": G.nodes[e["from"]].get("name", e["from"]),
                            "Type": e.get("relationship_type", "").replace("_", " "),
                            "To": G.nodes[e["to"]].get("name", e["to"]),
                        }
                        for e in nb["edges"][:30]
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
            with st.expander("Technical details", expanded=False):
                st.write(f"**Node ID:** `{selected_id}`")

    tab_path, tab_cent = st.tabs(["Path Finder", "Centrality & Communities"])
    with tab_path:
        all_labels = {
            f"{d.get('name', nid)} ({d.get('entity_type', '')})": nid
            for nid, d in all_nodes_sorted
        }
        all_keys = list(all_labels.keys())
        p1, p2, p3, p4 = st.columns([2.5, 2.5, 1.3, 1.2])
        with p1:
            src_lbl = st.selectbox("From entity", all_keys, index=0, key="path_from")
        with p2:
            tgt_lbl = st.selectbox("To entity", all_keys, index=min(1, len(all_keys) - 1), key="path_to")
        with p3:
            max_path_depth = st.number_input("Max depth", min_value=1, max_value=15, value=6, key="path_max_depth")
        with p4:
            st.write("")
            find_clicked = st.button("Find Path", key="btn_find_path", type="primary", use_container_width=True)

        if find_clicked:
            sp = shortest_path(G, all_labels[src_lbl], all_labels[tgt_lbl], direction=direction)
            st.session_state["graph_highlight_path"] = sp
            if not sp:
                notice("warning", "No path found between those entities for the selected direction.")
            else:
                chain = " → ".join(G.nodes[n].get("name", n) for n in sp)
                notice("success", f"Shortest path ({len(sp) - 1} hops): {chain}")
                simples = all_simple_paths(
                    G, all_labels[src_lbl], all_labels[tgt_lbl], max_depth=int(max_path_depth), limit=10, direction=direction
                )
                if len(simples) > 1:
                    st.caption(f"Alternative simple paths (up to depth {int(max_path_depth)}):")
                    for path in simples:
                        st.write("- " + " → ".join(G.nodes[n].get("name", n) for n in path))

    with tab_cent:
        centrality_rows = compute_centrality(G)
        st.dataframe(
            [
                {
                    "Name": r["name"],
                    "Type": r["entity_type"],
                    "Degree": r["degree"],
                    "Betweenness": r["betweenness"],
                    "Closeness": r["closeness"],
                    "Community": r["community"],
                }
                for r in centrality_rows
            ],
            use_container_width=True,
            hide_index=True,
        )


# ---------------------------------------------------------------------------
# Intelligence
# ---------------------------------------------------------------------------

def _render_intelligence_page() -> None:
    """Intelligence page with slim disclaimer, anomaly cards, cross-inv links, analytics, and reports."""
    page_header("Intelligence", "Anomaly indicators, cross-investigation links, findings, and reports.")
    pid = _require_project("Intelligence")
    if pid is None:
        return
    iid = st.session_state.get("selected_investigation_id")

    notice("neutral", INDICATOR_DISCLAIMER)

    tab_anom, tab_cross, tab_analytics, tab_reports = st.tabs(
        ["Anomalies", "Cross-Investigation Links", "Analytics", "Findings & Reports"]
    )

    with tab_anom:
        with st.expander("Detector Configuration", expanded=False):
            c1, c2, c3, c4, c5 = st.columns(5)
            mad_thr = c1.number_input("MAD z-score >", value=3.5, min_value=1.0, step=0.5, key="anom_mad")
            if_cont = c2.number_input("IsolationForest cont.", value=0.05, min_value=0.01, max_value=0.5, step=0.01, key="anom_if")
            rep_min = c3.number_input("Repeat min count", value=3, min_value=2, max_value=20, key="anom_rep")
            burst_k = c4.number_input("Burst std mult.", value=3.0, min_value=1.0, step=0.5, key="anom_burst")
            deg_pct = c5.number_input("Degree percentile", value=95.0, min_value=50.0, max_value=99.9, step=1.0, key="anom_deg")

        run_key = f"anomalies_cache_{pid}"
        if st.button("Run Anomaly Detection", key="btn_run_anomalies", type="primary"):
            with st.spinner("Running anomaly detectors..."):
                st.session_state[run_key] = detect_anomalies(
                    pid,
                    investigation_id=iid,
                    mad_threshold=float(mad_thr),
                    iforest_contamination=float(if_cont),
                    repeat_min_count=int(rep_min),
                    burst_std_multiplier=float(burst_k),
                    degree_percentile=float(deg_pct),
                    log_audit=True,
                )
            st.toast("Anomaly scan completed.")
            st.rerun()

        anomalies = st.session_state.get(run_key)
        if anomalies is None:
            anomalies = detect_anomalies(pid, investigation_id=iid, log_audit=False)
            st.session_state[run_key] = anomalies

        if not anomalies:
            empty_state(
                "No anomalies detected",
                "Import transaction data or adjust detector thresholds above, then run Anomaly Detection.",
            )
        else:
            f1, f2 = st.columns(2)
            with f1:
                cats = ["All"] + sorted({a["category"] for a in anomalies})
                sel_cat = st.selectbox("Filter by category", cats, key="anom_filter_cat")
            with f2:
                sel_sev = st.selectbox("Filter by severity", ["All", "high", "medium", "low"], key="anom_filter_sev")

            filtered = [
                a for a in anomalies
                if (sel_cat == "All" or a["category"] == sel_cat)
                and (sel_sev == "All" or a["severity_label"] == sel_sev)
            ]

            for idx, a in enumerate(filtered):
                with st.container(key=f"anom_card_{idx}"):
                    h_l, h_r = st.columns([4, 1.3])
                    with h_l:
                        rev_badge = badge("Reviewed", "configured") if a["reviewed"] else ""
                        st.markdown(
                            f"{badge(a['severity_label'].title(), a['severity_label'])} "
                            f"{badge(a['category'].title(), 'neutral')} {rev_badge}",
                            unsafe_allow_html=True,
                        )
                    with h_r:
                        if not a["reviewed"]:
                            if st.button("Mark as Reviewed", key=f"btn_review_{a['anomaly_id']}", use_container_width=True):
                                mark_anomaly_reviewed(pid, a["anomaly_id"], investigation_id=iid)
                                a["reviewed"] = True
                                st.session_state[run_key] = anomalies
                                st.toast("Marked as reviewed (not a Verified Finding).")
                                st.rerun()
                    st.write(a["reason"])
                    m_text = " · ".join(f"{k.replace('_', ' ')}: **{v}**" for k, v in a["measurements"].items())
                    st.caption(f"Measurements: {m_text} · Supporting records: {len(a['supporting_source_record_ids'])}")
                    with st.expander("Supporting records & technical details", expanded=False):
                        st.write(f"**Anomaly ID:** `{a['anomaly_id']}` · **Score:** {a['severity']}")
                        sr_rows = []
                        for sid in a["supporting_source_record_ids"]:
                            rec = get_source_record(sid)
                            if rec:
                                sr_rows.append(
                                    {
                                        "File": rec["filename"],
                                        "Row": rec["row_ref"],
                                        "SHA-256": short_hash(rec["sha256"]),
                                        "Imported": format_ts(rec["import_timestamp"]),
                                    }
                                )
                        if sr_rows:
                            st.dataframe(sr_rows, use_container_width=True, hide_index=True)

    with tab_cross:
        section_title("Project-wide shared entities")
        shared = build_shared_entity_report(pid)
        if not shared:
            empty_state("No shared entities found", "Entities appearing in two or more investigations will be listed here.")
        else:
            st.dataframe(
                [
                    {
                        "Name": s["name"],
                        "Type": s["entity_type"],
                        "Investigations": ", ".join(s["investigations"]),
                        "Count": s["investigation_count"],
                        "Source Records": len(s["source_record_ids"]),
                    }
                    for s in shared
                ],
                use_container_width=True,
                hide_index=True,
            )

        section_title("Check a single entity")
        all_ents = list_entities(pid, limit=1000)
        if all_ents:
            emap = {f"{e['name']} ({e['entity_type']})": e["entity_id"] for e in all_ents}
            picked = emap[st.selectbox("Select entity", list(emap.keys()), key="cross_entity_pick")]
            info = find_cross_investigation_links(picked, project_id=pid)
            if info["is_shared"]:
                notice("info", f"{info['name']} appears in {info['investigation_count']} investigations: {', '.join(info['investigations'])}.")
            else:
                st.caption(f"{info.get('name', picked)} appears in: {', '.join(info['investigations']) or 'none tagged'}.")

    with tab_analytics:
        tx_rels = list_relationships(pid, relationship_type="transferred_to", limit=5000)
        if not tx_rels:
            empty_state("No transaction data for charts", "Import transactions in Data Ingestion and extract entities first.")
        else:
            tx_df = pd.DataFrame(
                [
                    {
                        "Transaction": (r.get("attributes") or {}).get("transaction_id", r["relationship_id"]),
                        "Amount": float(str((r.get("attributes") or {}).get("amount", 0)).replace(",", "")),
                        "Day": str(r.get("event_timestamp") or "")[:10],
                    }
                    for r in tx_rels
                ]
            )
            c1, c2 = st.columns(2)
            with c1:
                fig_amt = px.bar(tx_df, x="Transaction", y="Amount", title="Transaction Amounts", color_discrete_sequence=[THEME["accent"]])
                apply_plotly_theme(fig_amt)
                fig_amt.update_layout(height=360)
                st.plotly_chart(fig_amt, use_container_width=True)
            with c2:
                daily = tx_df[tx_df["Day"] != ""].groupby("Day").size().reset_index(name="Count")
                fig_day = px.bar(daily, x="Day", y="Count", title="Transactions per Day", color_discrete_sequence=[THEME["info"]])
                apply_plotly_theme(fig_day)
                fig_day.update_layout(height=360)
                st.plotly_chart(fig_day, use_container_width=True)

    with tab_reports:
        if not iid:
            empty_state(
                "Select an investigation for findings & reports",
                "Findings and exported 15-section reports are scoped to one investigation.",
                button=("Open Project Investigations", "btn_rep_goto_inv", lambda: _goto("Projects", mode="detail")),
            )
            return

        section_title("Findings")
        all_findings = list_findings(pid, investigation_id=iid)
        if not all_findings:
            empty_state(
                "No findings recorded yet",
                "Ask the AI Investigator to save a hypothesis, then review and promote it here with supporting IDs.",
                button=("Go to AI Investigator", "btn_rep_goto_ai", lambda: _goto("AI Investigator")),
            )
        else:
            for f in all_findings:
                st.markdown(f"**{html.escape(f['title'])}** &nbsp; {info_class_badge(f['information_class'])}", unsafe_allow_html=True)
                st.write(f["summary"])
                st.caption(
                    f"Supporting entities: {len(f['supporting_entity_ids'])} · "
                    f"relationships: {len(f['supporting_relationship_ids'])} · "
                    f"records: {len(f['source_record_ids'])}"
                )
                if f["information_class"] == "ai_hypothesis":
                    if st.button("Promote to Verified Finding", key=f"promote_{f['finding_id']}", type="primary"):
                        try:
                            promote_hypothesis_to_verified(f["finding_id"], analyst_label="analyst")
                            st.toast("Promoted to Verified Finding.")
                            st.rerun()
                        except ValueError as exc:
                            notice("error", str(exc))
                with st.expander("Technical details", expanded=False):
                    st.write(f"**Finding ID:** `{f['finding_id']}`")
                    st.write(f"**Entities:** {f['supporting_entity_ids']}")
                    st.write(f"**Relationships:** {f['supporting_relationship_ids']}")
                    st.write(f"**Source records:** {f['source_record_ids']}")

        section_title("Generate 15-section report")
        rpt_title = st.text_input("Report title (optional)", key="rpt_title_input")
        rpt_question = st.text_input("Investigative question", key="rpt_question_input")
        if st.button("Generate Report (Markdown + DOCX)", key="btn_gen_report", type="primary"):
            with st.spinner("Generating 15-section report..."):
                rpt = generate_report(pid, iid, title=rpt_title or None, question=rpt_question)
            st.session_state["last_generated_report"] = rpt
            st.toast("Report generated.")
            notice("success", f"Report '{rpt['title']}' is ready to download.")

        latest = st.session_state.get("last_generated_report")
        if latest and latest.get("investigation_id") == iid:
            d1, d2 = st.columns(2)
            with d1:
                st.download_button(
                    "Download Markdown",
                    data=latest["content_markdown"],
                    file_name=f"{latest['report_id']}.md",
                    mime="text/markdown",
                    use_container_width=True,
                )
            with d2:
                docx_file = Path(latest["export_path"])
                if docx_file.is_file():
                    st.download_button(
                        "Download DOCX",
                        data=docx_file.read_bytes(),
                        file_name=docx_file.name,
                        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        use_container_width=True,
                    )
            with st.expander("Preview report Markdown", expanded=False):
                st.markdown(latest["content_markdown"])

        prev_reports = list_reports(pid, investigation_id=iid)
        if prev_reports:
            st.caption("Previously generated reports")
            st.dataframe(
                [{"Title": r["title"], "Created": format_ts(r["created_at"])} for r in prev_reports],
                use_container_width=True,
                hide_index=True,
            )


# ---------------------------------------------------------------------------
# AI Investigator
# ---------------------------------------------------------------------------

def _render_ai_investigator_page() -> None:
    """AI Investigator page with compatible-model gating, chat bubbles, and tool trace."""
    page_header("AI Investigator", "Ask questions across the whole project using tool-grounded analysis.")
    pid, iid = _require_investigation("AI Investigator")
    if pid is None or iid is None:
        return

    compat_models = get_agent_compatible_models()
    if not compat_models:
        notice(
            "warning",
            "No AI model has passed the tool-calling compatibility tests yet. "
            "Open AI Providers in Administration and run the compatibility test first.",
        )
        if st.button("Go to AI Providers", key="btn_goto_ai_providers", type="primary"):
            st.session_state["active_page"] = "Administration"
            st.rerun()
        return

    left_col, right_col = st.columns([1.2, 3])
    with left_col:
        st.markdown("**Model**")
        model_opts = {f"{m['provider'].upper()} — {m['model']}": (m["provider"], m["model"]) for m in compat_models}
        chosen_lbl = st.selectbox("Agent-compatible model", list(model_opts.keys()), key="ai_model_pick")
        chosen_provider, chosen_model = model_opts[chosen_lbl]

        if st.button("New conversation", key="btn_new_conv", use_container_width=True, type="primary"):
            conv = create_conversation(pid, iid, title="Investigation Chat")
            st.session_state["active_conversation_id"] = conv["conversation_id"]
            st.toast("Started new conversation.")
            st.rerun()

        view_scope = st.radio(
            "Show conversations from",
            ["Selected Investigation", "All Project Conversations"],
            key="ai_conv_scope",
        )
        convs = list_conversations(
            pid,
            investigation_id=iid if view_scope == "Selected Investigation" else None,
        )
        if not convs:
            st.caption("No conversations yet.")
            st.session_state["active_conversation_id"] = None
        else:
            conv_labels = {
                f"{c['title']} — {c['investigation_name']} ({format_ts(c['updated_at'])})": c["conversation_id"]
                for c in convs
            }
            active_cid = st.session_state.get("active_conversation_id")
            default_idx = list(conv_labels.values()).index(active_cid) if active_cid in conv_labels.values() else 0
            picked_conv = st.radio("Conversations", list(conv_labels.keys()), index=default_idx, key="ai_conv_pick")
            st.session_state["active_conversation_id"] = conv_labels[picked_conv]

    with right_col:
        active_cid = st.session_state.get("active_conversation_id")
        if not active_cid:
            empty_state(
                "Start a conversation",
                "Click 'New conversation' on the left to ask the AI Investigator a question.",
            )
            return

        msgs = get_conversation_messages(active_cid)
        for m in msgs:
            with st.chat_message("user" if m["role"] == "user" else "assistant"):
                st.markdown(info_class_badge(m["information_class"]), unsafe_allow_html=True)
                st.markdown(m["content"])
                meta_bits = [format_ts(m["created_at"])]
                if m["role"] == "assistant":
                    steps_used = max((t.get("step", 0) for t in m["tool_trace"]), default=0)
                    meta_bits.append(f"Steps: {steps_used}/{MAX_AGENT_STEPS}")
                    if m["provider"]:
                        meta_bits.append(f"{m['provider']}/{m['model']}")
                st.caption(" · ".join(meta_bits))
                if m["tool_trace"]:
                    with st.expander(f"Tool Trace ({len(m['tool_trace'])} call(s))", expanded=False):
                        for t in m["tool_trace"]:
                            status = badge("OK", "configured") if t.get("ok") else badge("Error", "missing")
                            st.markdown(
                                f"**Step {t.get('step')} — {html.escape(str(t.get('tool_name')))}** {status}",
                                unsafe_allow_html=True,
                            )
                            st.code(str(t.get("arguments")), language="json")
                            st.json(t.get("result"))

        prompt = st.chat_input("Ask the AI Investigator (searches project-wide, cites IDs)...")
        if prompt:
            with st.spinner("Investigating with tools..."):
                try:
                    res = run_agent(
                        project_id=pid,
                        investigation_id=iid,
                        conversation_id=active_cid,
                        user_message=prompt,
                        provider=chosen_provider,
                        model=chosen_model,
                        allow_fallback=True,
                    )
                    if res["stopped_by_cap"]:
                        notice("warning", f"Reached step cap ({res['steps_taken']}/{MAX_AGENT_STEPS}).")
                    st.rerun()
                except ProviderError as exc:
                    notice("error", f"Could not reach an AI provider: {exc}")


# ---------------------------------------------------------------------------
# Administration (Audit Log + AI Providers)
# ---------------------------------------------------------------------------

def _render_administration_page() -> None:
    """Administration page with readable paginated Audit Log and clean AI Providers rows."""
    page_header("Administration", "Audit trail, AI provider settings, compatibility checks, and usage logs.")
    tab_audit, tab_ai = st.tabs(["Audit Log", "AI Providers"])

    with tab_audit:
        pid = st.session_state.get("selected_project_id")
        invs = list_investigations(pid) if pid else []
        inv_map = {i["investigation_id"]: i["name"] for i in invs}
        inv_opts: dict[str, str | None] = {"All investigations": None}
        for i in invs:
            inv_opts[i["name"]] = i["investigation_id"]

        event_opts: dict[str, str | None] = {"All events": None}
        for code, label in EVENT_TYPE_LABELS.items():
            event_opts[label] = code

        af1, af2, af3 = st.columns(3)
        with af1:
            sel_inv_lbl = st.selectbox("Investigation", list(inv_opts.keys()), key="audit_inv_filter")
            f_inv = inv_opts[sel_inv_lbl]
        with af2:
            sel_evt_lbl = st.selectbox("Activity type", list(event_opts.keys()), key="audit_type_filter")
            f_type = event_opts[sel_evt_lbl]
        with af3:
            f_analyst = st.text_input("Analyst label", placeholder="Any analyst", key="audit_analyst_filter").strip() or None

        af4, af5, af6 = st.columns(3)
        with af4:
            f_entity = st.text_input("Entity / reference", placeholder="Optional ID", key="audit_entity_filter").strip() or None
        with af5:
            d_from = st.date_input("From date", value=None, key="audit_from_date")
            f_from = f"{d_from.isoformat()}T00:00:00+00:00" if isinstance(d_from, date) else None
        with af6:
            d_to = st.date_input("To date", value=None, key="audit_to_date")
            f_to = f"{d_to.isoformat()}T23:59:59+00:00" if isinstance(d_to, date) else None

        events = list_events(
            project_id=pid if pid else None,
            investigation_id=f_inv,
            event_type=f_type,
            entity_id=f_entity,
            analyst_label=f_analyst,
            date_from=f_from,
            date_to=f_to,
            limit=1000,
        )

        if not events:
            empty_state("No audit events match", "Try clearing one or more filters above.")
        else:
            page_size = 15
            total_pages = max(1, (len(events) + page_size - 1) // page_size)
            pc1, pc2 = st.columns([4, 1.2])
            with pc1:
                st.caption(f"Showing {len(events)} event(s) · Page size {page_size}")
            with pc2:
                page_num = int(st.number_input("Page", min_value=1, max_value=total_pages, value=1, step=1, key="audit_page_num"))

            start = (page_num - 1) * page_size
            slice_events = events[start : start + page_size]

            table_rows = [
                {
                    "Time": format_ts(e["created_at"]),
                    "Event": format_event_type(e["event_type"]),
                    "Investigation": inv_map.get(e["investigation_id"], "Project-wide") if e.get("investigation_id") else "Project-wide",
                    "Entity": short_hash(e["entity_id"], 14) if e.get("entity_id") else "—",
                    "Analyst": e.get("analyst_label") or "analyst",
                    "Details": format_details_plain(e.get("details_json")),
                }
                for e in slice_events
            ]
            st.dataframe(table_rows, use_container_width=True, hide_index=True)

            with st.expander("Technical details (raw audit metadata)", expanded=False):
                st.dataframe(slice_events, use_container_width=True, hide_index=True)

    with tab_ai:
        notice("info", "API keys are loaded from .env only and are never displayed, stored in the database, or logged.")
        providers = list_provider_settings()

        for p in providers:
            pname = p["provider"]
            with st.container(key=f"prov_row_{pname}"):
                h1, h2, h3 = st.columns([2, 2, 1.5])
                with h1:
                    active_html = f" {badge('Active', 'active')}" if p["is_active"] else ""
                    st.markdown(f"**{pname.upper()}**{active_html}", unsafe_allow_html=True)
                with h2:
                    key_html = badge("Configured", "configured") if p["key_configured"] else badge("Missing", "missing")
                    st.markdown(f"API Key: {key_html} · Priority {p['priority']}", unsafe_allow_html=True)
                with h3:
                    st.markdown(
                        f"Default: **{html.escape(p['default_model'])}**",
                        unsafe_allow_html=True,
                    )

                with st.expander(f"Configure & test {pname.upper()}", expanded=p["is_active"]):
                    c1, c2, c3 = st.columns([2.2, 1.2, 1.2])
                    with c1:
                        models_csv = st.text_input("Models (comma-separated)", value=", ".join(p["models"]), key=f"adm_models_{pname}")
                        default_model = st.text_input("Default model", value=p["default_model"], key=f"adm_default_{pname}")
                    with c2:
                        enabled = st.checkbox("Enabled", value=p["enabled"], key=f"adm_enabled_{pname}")
                        priority = st.number_input("Fallback priority", value=int(p["priority"]), min_value=1, max_value=99, key=f"adm_prio_{pname}")
                    with c3:
                        st.write("")
                        if st.button("Save", key=f"adm_save_{pname}", use_container_width=True):
                            parsed_models = [m.strip() for m in models_csv.split(",") if m.strip()]
                            update_provider_settings(pname, default_model=default_model, models=parsed_models, enabled=enabled, priority=int(priority))
                            st.toast(f"Saved {pname.upper()} settings.")
                            st.rerun()
                        if st.button("Set Active", key=f"adm_active_{pname}", disabled=p["is_active"], use_container_width=True):
                            set_active_provider(pname)
                            st.toast(f"{pname.upper()} is now active.")
                            st.rerun()

                    t1, t2, _ = st.columns([1.6, 2, 2])
                    with t1:
                        if st.button("Test Connectivity", key=f"adm_conn_{pname}", use_container_width=True):
                            with st.spinner("Testing connectivity..."):
                                res = test_connectivity(pname, model=default_model)
                            if res["ok"]:
                                notice("success", f"Connected ({res['model']}): {res['reply']}")
                            else:
                                notice("error", f"Connection failed: {res['error']}")
                    with t2:
                        if st.button("Run Compatibility Test", key=f"adm_compat_{pname}", type="primary", use_container_width=True):
                            with st.spinner("Running plain, single-tool, and multi-step tool tests..."):
                                cres = run_compatibility_test(pname, default_model)
                            if cres["agent_compatible"]:
                                st.toast(f"{default_model} is agent-compatible.")
                            else:
                                notice("warning", f"{default_model} did not pass both tool-calling tests.")
                            st.rerun()

        section_title("Compatibility test results")
        compat_rows = list_compat_results()
        if not compat_rows:
            st.caption("No compatibility tests run yet.")
        else:
            st.dataframe(
                [
                    {
                        "Provider": r["provider"].upper(),
                        "Model": r["model"],
                        "Plain": "Pass" if r["plain_ok"] else "Fail",
                        "Single Tool": "Pass" if r["single_tool_ok"] else "Fail",
                        "Multi-Step Tool": "Pass" if r["multi_tool_ok"] else "Fail",
                        "Agent Compatible": "Yes" if r["agent_compatible"] else "No",
                        "Tested": format_ts(r["tested_at"]),
                    }
                    for r in compat_rows
                ],
                use_container_width=True,
                hide_index=True,
            )

        section_title("Usage & error log")
        logs = list_usage_logs(limit=100)
        if not logs:
            st.caption("No AI API calls recorded yet.")
        else:
            st.dataframe(
                [
                    {
                        "Time": format_ts(l["created_at"]),
                        "Provider": l["provider"].upper(),
                        "Model": l["model"],
                        "Operation": l["operation"].replace("_", " ").title(),
                        "Status": l["status"].title(),
                        "Tokens": int(l.get("prompt_tokens", 0)) + int(l.get("completion_tokens", 0)),
                        "Latency (ms)": l["latency_ms"],
                        "Error": l["error_message"] or "—",
                    }
                    for l in logs
                ],
                use_container_width=True,
                hide_index=True,
            )


def main() -> None:
    """Run the Meow Meow Streamlit application with friendly error handling."""
    inject_css()
    _render_top_ribbon()
    _render_context_bar()

    page = st.session_state["active_page"]
    with st.container(key="mm_content"):
        try:
            if page == "Projects":
                _render_projects_page()
            elif page == "Overview":
                _render_overview_page()
            elif page == "Data Ingestion":
                _render_data_ingestion_page()
            elif page == "Entity Resolution":
                _render_entity_resolution_page()
            elif page == "Graph Explorer":
                _render_graph_explorer_page()
            elif page == "Intelligence":
                _render_intelligence_page()
            elif page == "AI Investigator":
                _render_ai_investigator_page()
            elif page == "Administration":
                _render_administration_page()
        except Exception as exc:
            notice(
                "error",
                f"Something went wrong while loading {page}. "
                f"Please check your selected project or investigation and try again. ({exc})",
            )


if __name__ == "__main__":
    main()
