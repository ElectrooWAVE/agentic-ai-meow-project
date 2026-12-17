"""Centralized CSS variable theme, formatting helpers, and reusable UI components."""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from typing import Any, Callable

import streamlit as st

# Single source of truth for palette values (also emitted as CSS custom properties).
THEME: dict[str, str] = {
    "ribbon": "#0F172A",
    "ribbon_text": "#CBD5E1",
    "ribbon_hover": "rgba(255,255,255,0.08)",
    "accent": "#0E7490",
    "accent_dark": "#155E75",
    "accent_bright": "#22D3EE",
    "bg": "#FFFFFF",
    "surface": "#F8FAFC",
    "surface_2": "#F1F5F9",
    "border": "#E2E8F0",
    "border_strong": "#CBD5E1",
    "text": "#0F172A",
    "muted": "#475569",
    "disabled_nav": "#94A3B8",
    "success": "#15803D",
    "success_bg": "#F0FDF4",
    "warning": "#B45309",
    "warning_bg": "#FFFBEB",
    "danger": "#B91C1C",
    "danger_bg": "#FEF2F2",
    "info": "#0369A1",
    "info_bg": "#F0F9FF",
    "sev_high_bg": "#FEE2E2",
    "sev_med_bg": "#FEF3C7",
    "sev_low_bg": "#E0F2FE",
    "hyp_fg": "#6D28D9",
    "hyp_bg": "#EDE9FE",
    "edge": "#94A3B8",
    "path_highlight": "#F59E0B",
}

GRAPH_NODE_COLORS: dict[str, str] = {
    "Person": THEME["accent"],
    "Account": "#1D4ED8",
    "Phone": "#7C3AED",
    "Device": THEME["warning"],
    "IPAddress": THEME["muted"],
    "Complaint": THEME["danger"],
}

FONT_STACK = '"Segoe UI Variable", "Segoe UI", system-ui, -apple-system, sans-serif'

NOTICE_VARS: dict[str, tuple[str, str, str]] = {
    "info": ("var(--mm-info)", "var(--mm-info-bg)", "var(--mm-border-strong)"),
    "success": ("var(--mm-success)", "var(--mm-success-bg)", "var(--mm-border-strong)"),
    "warning": ("var(--mm-warning)", "var(--mm-warning-bg)", "var(--mm-border-strong)"),
    "error": ("var(--mm-danger)", "var(--mm-danger-bg)", "var(--mm-border-strong)"),
    "neutral": ("var(--mm-muted)", "var(--mm-surface)", "var(--mm-border)"),
}

BADGE_VARS: dict[str, tuple[str, str, str]] = {
    "source_evidence": ("var(--mm-surface-2)", "var(--mm-muted)", "var(--mm-border-strong)"),
    "analyst_note": ("var(--mm-sev-med-bg)", "var(--mm-warning)", "var(--mm-warning)"),
    "ai_hypothesis": ("var(--mm-hyp-bg)", "var(--mm-hyp-fg)", "var(--mm-hyp-fg)"),
    "verified_finding": ("var(--mm-success-bg)", "var(--mm-success)", "var(--mm-success)"),
    "high": ("var(--mm-sev-high-bg)", "var(--mm-danger)", "var(--mm-danger)"),
    "medium": ("var(--mm-sev-med-bg)", "var(--mm-warning)", "var(--mm-warning)"),
    "low": ("var(--mm-sev-low-bg)", "var(--mm-info)", "var(--mm-info)"),
    "configured": ("var(--mm-success-bg)", "var(--mm-success)", "var(--mm-success)"),
    "missing": ("var(--mm-sev-high-bg)", "var(--mm-danger)", "var(--mm-danger)"),
    "validated": ("var(--mm-success-bg)", "var(--mm-success)", "var(--mm-success)"),
    "pending": ("var(--mm-sev-med-bg)", "var(--mm-warning)", "var(--mm-warning)"),
    "failed": ("var(--mm-sev-high-bg)", "var(--mm-danger)", "var(--mm-danger)"),
    "imported": ("var(--mm-info-bg)", "var(--mm-info)", "var(--mm-info)"),
    "active": ("var(--mm-info-bg)", "var(--mm-accent)", "var(--mm-accent)"),
    "neutral": ("var(--mm-surface-2)", "var(--mm-muted)", "var(--mm-border-strong)"),
}

INFO_CLASS_LABELS: dict[str, str] = {
    "source_evidence": "Source Evidence",
    "analyst_note": "Analyst Note",
    "ai_hypothesis": "AI Hypothesis",
    "verified_finding": "Verified Finding",
}

EVENT_TYPE_LABELS: dict[str, str] = {
    "project_created": "Project created",
    "project_renamed": "Project renamed",
    "investigation_created": "Investigation created",
    "investigation_renamed": "Investigation renamed",
    "data_imported": "Data imported",
    "files_staged": "Files staged",
    "file_removed": "Staged file removed",
    "queue_cleared": "Staging queue cleared",
    "mapping_saved": "Column mapping saved",
    "import_started": "Import started",
    "import_succeeded": "Import succeeded",
    "import_failed": "Import failed",
    "entities_extracted": "Entities extracted",
    "entity_merged": "Entities merged",
    "entity_unmerged": "Entities unmerged",
    "merge_suggestion_rejected": "Suggestion rejected",
    "relationship_transformed": "Relationship updated",
    "anomaly_detection_run": "Anomaly scan run",
    "anomaly_reviewed": "Anomaly reviewed",
    "ai_agent_run": "AI investigation run",
    "analyst_note_added": "Analyst note added",
    "finding_verified": "Finding verified",
    "report_generated": "Report generated",
}


def format_ts(raw_ts: str | None) -> str:
    """Format an ISO-8601 timestamp as '16 Dec 2026, 04:25 UTC'."""
    if not raw_ts:
        return "—"
    text = str(raw_ts).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt.strftime("%d %b %Y, %H:%M UTC")
    except ValueError:
        return text[:19]


def short_hash(value: str | None, length: int = 12) -> str:
    """Return a shortened SHA-256 hash for primary tables."""
    if not value:
        return "—"
    s = str(value).strip()
    return f"{s[:length]}…" if len(s) > length else s


def format_event_type(event_type: str | None) -> str:
    """Convert snake_case audit event types to plain English labels."""
    if not event_type:
        return "Unknown"
    return EVENT_TYPE_LABELS.get(event_type, event_type.replace("_", " ").capitalize())


def format_details_plain(details_json: str | None) -> str:
    """Convert audit details JSON to readable plain English summary text."""
    if not details_json:
        return "—"
    try:
        data = json.loads(details_json)
    except (TypeError, ValueError):
        return str(details_json)[:140]
    if not isinstance(data, dict) or not data:
        return "—"

    if "old_name" in data and "new_name" in data:
        return f"Renamed from '{data['old_name']}' to '{data['new_name']}'"
    if "filename" in data and "row_count" in data:
        return f"Imported {data['filename']} ({data['row_count']} records)"
    if "display_name" in data and "member_entity_ids" in data:
        return f"{data['display_name']} ({len(data['member_entity_ids'])} members)"
    if "total_entities" in data and "total_relationships" in data:
        return f"{data['total_entities']} entities, {data['total_relationships']} relationships"
    if "anomaly_count" in data:
        return f"Found {data['anomaly_count']} indicator(s)"
    if "steps_taken" in data:
        model = data.get("model") or ""
        return f"{data['steps_taken']} step(s)" + (f" via {model}" if model else "")
    if "title" in data:
        return f"Report: {data['title']}"
    if "name" in data:
        return f"Name: {data['name']}"
    if "note" in data and data["note"]:
        return str(data["note"])
    if "message" in data:
        return str(data["message"])

    parts: list[str] = []
    for k, v in data.items():
        if k in ("source_file_id", "merged_entity_id", "finding_id", "report_id", "mapping", "warnings"):
            continue
        if isinstance(v, (str, int, float, bool)):
            parts.append(f"{k.replace('_', ' ')}: {v}")
        if len(parts) >= 3:
            break
    return "; ".join(parts) if parts else "Recorded"


def apply_plotly_theme(fig: Any, *, is_graph: bool = False) -> Any:
    """Apply the Meow Meow white Plotly theme and node/edge colours from THEME."""
    if is_graph:
        for trace in getattr(fig, "data", ()):
            tname = getattr(trace, "name", "") or ""
            if tname == "Relationships":
                trace.line.color = THEME["edge"]
            elif tname == "Highlighted Path":
                trace.line.color = THEME["path_highlight"]
            elif tname in GRAPH_NODE_COLORS:
                trace.marker.color = GRAPH_NODE_COLORS[tname]
                trace.textfont.color = THEME["text"]
                trace.textfont.family = FONT_STACK
    fig.update_layout(
        template="plotly_white",
        plot_bgcolor=THEME["bg"],
        paper_bgcolor=THEME["bg"],
        font={"family": FONT_STACK, "color": THEME["text"], "size": 14},
    )
    return fig


def inject_css() -> None:
    """Inject the complete CSS-variable-driven Meow Meow stylesheet."""
    st.markdown(
        f"""
        <style>
        :root {{
            --mm-ribbon: {THEME["ribbon"]};
            --mm-ribbon-text: {THEME["ribbon_text"]};
            --mm-ribbon-hover: {THEME["ribbon_hover"]};
            --mm-accent: {THEME["accent"]};
            --mm-accent-dark: {THEME["accent_dark"]};
            --mm-accent-bright: {THEME["accent_bright"]};
            --mm-bg: {THEME["bg"]};
            --mm-surface: {THEME["surface"]};
            --mm-surface-2: {THEME["surface_2"]};
            --mm-border: {THEME["border"]};
            --mm-border-strong: {THEME["border_strong"]};
            --mm-text: {THEME["text"]};
            --mm-muted: {THEME["muted"]};
            --mm-disabled-nav: {THEME["disabled_nav"]};
            --mm-success: {THEME["success"]};
            --mm-success-bg: {THEME["success_bg"]};
            --mm-warning: {THEME["warning"]};
            --mm-warning-bg: {THEME["warning_bg"]};
            --mm-danger: {THEME["danger"]};
            --mm-danger-bg: {THEME["danger_bg"]};
            --mm-info: {THEME["info"]};
            --mm-info-bg: {THEME["info_bg"]};
            --mm-sev-high-bg: {THEME["sev_high_bg"]};
            --mm-sev-med-bg: {THEME["sev_med_bg"]};
            --mm-sev-low-bg: {THEME["sev_low_bg"]};
            --mm-hyp-fg: {THEME["hyp_fg"]};
            --mm-hyp-bg: {THEME["hyp_bg"]};
        }}

        /* ---- Viewport & Baseline Typography ---- */
        html, body, #root, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
            background-color: var(--mm-bg) !important;
            color: var(--mm-text) !important;
            font-family: {FONT_STACK} !important;
            font-size: 15px !important;
            color-scheme: light !important;
            margin: 0 !important;
            padding: 0 !important;
            width: 100% !important;
            min-height: 100vh !important;
            overflow-x: hidden !important;
        }}

        header[data-testid="stHeader"],
        div[data-testid="stToolbar"],
        div[data-testid="stDecoration"],
        div[data-testid="stStatusWidget"],
        section[data-testid="stSidebar"],
        footer {{
            display: none !important;
            visibility: hidden !important;
            height: 0 !important;
        }}

        [data-testid="stMainBlockContainer"],
        .block-container {{
            padding: 0 0 48px 0 !important;
            margin: 0 !important;
            max-width: 100% !important;
            width: 100% !important;
            background-color: var(--mm-bg) !important;
            gap: 0 !important;
        }}
        [data-testid="stMainBlockContainer"] > div[data-testid="stVerticalBlock"] {{
            gap: 0 !important;
        }}

        /* ---- Shared 1280px Centered Container ---- */
        .st-key-mm_content {{
            max-width: 1280px !important;
            margin: 0 auto !important;
            padding: 32px 32px 48px 32px !important;
            box-sizing: border-box !important;
            background-color: var(--mm-bg) !important;
            width: 100% !important;
        }}

        /* ---- Top Navigation Ribbon (Full-bleed bg, 1280px inner) ---- */
        .st-key-mm_ribbon {{
            background-color: var(--mm-ribbon) !important;
            width: 100% !important;
            padding: 0 !important;
            margin: 0 !important;
            min-height: 60px !important;
            display: flex !important;
            align-items: center !important;
        }}
        .st-key-mm_ribbon > div[data-testid="stVerticalBlock"] {{
            width: 100% !important;
            margin: 0 !important;
            padding: 0 !important;
            box-sizing: border-box !important;
            gap: 0 !important;
        }}
        .st-key-mm_ribbon div[data-testid="stHorizontalBlock"] {{
            max-width: 1280px !important;
            width: 100% !important;
            margin: 0 auto !important;
            padding: 0 32px !important;
            box-sizing: border-box !important;
            align-items: center !important;
            justify-content: flex-start !important;
            gap: 0 !important;
            min-height: 60px !important;
            flex-wrap: nowrap !important;
        }}
        .st-key-mm_ribbon div[data-testid="stColumn"] {{
            flex: 0 0 auto !important;
            width: auto !important;
            min-width: fit-content !important;
        }}
        .mm-brand {{
            color: #FFFFFF !important;
            font-size: 20px !important;
            font-weight: 700 !important;
            letter-spacing: -0.01em !important;
            line-height: 60px !important;
            white-space: nowrap !important;
            margin-right: 32px !important;
        }}
        .st-key-mm_ribbon div.stButton > button {{
            background-color: transparent !important;
            color: var(--mm-ribbon-text) !important;
            border: none !important;
            border-bottom: 3px solid transparent !important;
            border-radius: 0 !important;
            font-size: 14.5px !important;
            font-weight: 500 !important;
            padding: 0 14px !important;
            height: 60px !important;
            line-height: 60px !important;
            white-space: nowrap !important;
            box-shadow: none !important;
            margin: 0 !important;
            transition: background-color 0.12s ease, color 0.12s ease !important;
        }}
        .st-key-mm_ribbon div.stButton > button *,
        .st-key-mm_ribbon div.stButton > button p,
        .st-key-mm_ribbon div.stButton > button span,
        .st-key-mm_ribbon div.stButton > button div {{
            color: var(--mm-ribbon-text) !important;
            font-size: 14.5px !important;
            font-weight: 500 !important;
            margin: 0 !important;
            white-space: nowrap !important;
        }}
        .st-key-mm_ribbon div.stButton > button:hover {{
            background-color: var(--mm-ribbon-hover) !important;
            color: #FFFFFF !important;
        }}
        .st-key-mm_ribbon div.stButton > button:hover *,
        .st-key-mm_ribbon div.stButton > button:hover p {{
            color: #FFFFFF !important;
        }}
        .st-key-mm_ribbon div.stButton > button[kind="primary"] {{
            background-color: var(--mm-ribbon-hover) !important;
            color: #FFFFFF !important;
            border-bottom: 3px solid var(--mm-accent-bright) !important;
        }}
        .st-key-mm_ribbon div.stButton > button[kind="primary"] *,
        .st-key-mm_ribbon div.stButton > button[kind="primary"] p {{
            color: #FFFFFF !important;
            font-weight: 600 !important;
        }}
        .st-key-mm_ribbon div.stButton > button:disabled,
        .st-key-mm_ribbon div.stButton > button[disabled],
        .st-key-mm_ribbon div.stButton > button:disabled p,
        .st-key-mm_ribbon div.stButton > button[disabled] p,
        .st-key-mm_ribbon div.stButton > button:disabled span,
        .st-key-mm_ribbon div.stButton > button[disabled] span,
        .st-key-mm_ribbon div.stButton > button:disabled div[data-testid="stMarkdownContainer"],
        .st-key-mm_ribbon div.stButton > button[disabled] div[data-testid="stMarkdownContainer"] * {{
            background-color: transparent !important;
            color: #94A3B8 !important;
            -webkit-text-fill-color: #94A3B8 !important;
            border-color: transparent !important;
            opacity: 1 !important;
            cursor: not-allowed !important;
        }}
        .st-key-mm_ribbon [data-testid="stTooltipHoverTarget"],
        .st-key-mm_ribbon [data-testid="stTooltipHoverTarget"] * {{
            color: #94A3B8 !important;
        }}
        .st-key-mm_ribbon div.stButton > button:focus-visible {{
            outline: 2px solid var(--mm-accent-bright) !important;
            outline-offset: -2px !important;
        }}

        /* ---- Context Bar (directly below ribbon, white, 44px) ---- */
        .st-key-mm_context_bar {{
            background-color: var(--mm-bg) !important;
            border-bottom: 1px solid var(--mm-border) !important;
            width: 100% !important;
            margin: 0 !important;
            padding: 0 !important;
        }}
        .st-key-mm_context_bar > div[data-testid="stVerticalBlock"] {{
            width: 100% !important;
            margin: 0 !important;
            padding: 4px 0 !important;
            box-sizing: border-box !important;
            min-height: 44px !important;
            justify-content: center !important;
        }}
        .st-key-mm_context_bar div[data-testid="stHorizontalBlock"] {{
            max-width: 1280px !important;
            width: 100% !important;
            margin: 0 auto !important;
            padding: 0 32px !important;
            box-sizing: border-box !important;
            align-items: center !important;
            gap: 16px !important;
        }}
        .mm-breadcrumb {{
            font-size: 14px;
            color: var(--mm-muted);
            line-height: 36px;
            white-space: nowrap;
        }}
        .mm-breadcrumb strong {{
            color: var(--mm-text);
            font-weight: 600;
        }}
        .st-key-mm_context_bar div[data-baseweb="select"] > div {{
            min-height: 32px !important;
            height: 32px !important;
            font-size: 13.5px !important;
        }}

        /* ---- Headings & Text ---- */
        h1, h2, h3, h4 {{
            color: var(--mm-text) !important;
            font-family: {FONT_STACK} !important;
            font-weight: 600 !important;
        }}
        .st-key-mm_content p,
        .st-key-mm_content li,
        .st-key-mm_content label {{
            color: var(--mm-text);
            font-size: 15px;
        }}
        div[data-testid="stCaptionContainer"],
        div[data-testid="stCaptionContainer"] p {{
            color: var(--mm-muted) !important;
            font-size: 14px !important;
        }}
        .mm-page-header {{
            margin: 0 0 24px 0;
        }}
        .mm-page-title {{
            font-size: 28px;
            font-weight: 700;
            color: var(--mm-text);
            line-height: 1.2;
            margin: 0;
            letter-spacing: -0.02em;
        }}
        .mm-page-subtitle {{
            font-size: 15px;
            color: var(--mm-muted);
            margin-top: 6px;
            line-height: 1.45;
        }}
        .mm-section-title {{
            font-size: 18px;
            font-weight: 600;
            color: var(--mm-text);
            margin: 24px 0 12px 0;
        }}

        /* ---- Sharp Corners (2px max) ---- */
        .st-key-mm_content div.stButton > button,
        .st-key-mm_content div.stDownloadButton > button,
        .st-key-mm_content div.stFormSubmitButton > button,
        .st-key-mm_content div.stTextInput input,
        .st-key-mm_content div.stTextArea textarea,
        .st-key-mm_content div.stNumberInput input,
        .st-key-mm_content div.stDateInput input,
        .st-key-mm_content div[data-baseweb="input"],
        .st-key-mm_content div[data-baseweb="textarea"],
        .st-key-mm_content div[data-baseweb="select"] > div,
        div[data-testid="stFileUploader"] section,
        div[data-testid="stExpander"] details,
        div[data-testid="stAlert"] {{
            border-radius: 2px !important;
        }}

        /* ---- Buttons (Teal Primary, Outline Secondary) ---- */
        .st-key-mm_content div.stButton > button[kind="primary"],
        .st-key-mm_content div.stFormSubmitButton > button[kind="primary"],
        .st-key-mm_content div.stDownloadButton > button[kind="primary"] {{
            background-color: var(--mm-accent) !important;
            color: #FFFFFF !important;
            border: 1px solid var(--mm-accent) !important;
            font-size: 14px !important;
            font-weight: 600 !important;
            height: 36px !important;
            min-height: 36px !important;
            padding: 0 16px !important;
            box-shadow: none !important;
        }}
        .st-key-mm_content div.stButton > button[kind="primary"] *,
        .st-key-mm_content div.stFormSubmitButton > button[kind="primary"] * {{
            color: #FFFFFF !important;
            font-size: 14px !important;
            font-weight: 600 !important;
        }}
        .st-key-mm_content div.stButton > button[kind="primary"]:hover {{
            background-color: var(--mm-accent-dark) !important;
            border-color: var(--mm-accent-dark) !important;
        }}
        .st-key-mm_content div.stButton > button[kind="primary"]:focus-visible {{
            outline: 2px solid var(--mm-accent) !important;
            outline-offset: 2px !important;
        }}

        .st-key-mm_content div.stButton > button[kind="secondary"],
        .st-key-mm_content div.stDownloadButton > button,
        .st-key-mm_content div.stFormSubmitButton > button[kind="secondary"] {{
            background-color: var(--mm-bg) !important;
            color: var(--mm-accent) !important;
            border: 1px solid var(--mm-accent) !important;
            font-size: 14px !important;
            font-weight: 500 !important;
            height: 36px !important;
            min-height: 36px !important;
            padding: 0 16px !important;
            box-shadow: none !important;
        }}
        .st-key-mm_content div.stButton > button[kind="secondary"] *,
        .st-key-mm_content div.stDownloadButton > button *,
        .st-key-mm_content div.stFormSubmitButton > button[kind="secondary"] * {{
            color: var(--mm-accent) !important;
            font-size: 14px !important;
        }}
        .st-key-mm_content div.stButton > button[kind="secondary"]:hover,
        .st-key-mm_content div.stDownloadButton > button:hover {{
            background-color: var(--mm-info-bg) !important;
            border-color: var(--mm-accent-dark) !important;
        }}
        .st-key-mm_content div.stButton > button[kind="secondary"]:focus-visible {{
            outline: 2px solid var(--mm-accent) !important;
            outline-offset: 2px !important;
        }}
        .st-key-mm_content div.stButton > button:disabled,
        .st-key-mm_content div.stButton > button:disabled * {{
            background-color: var(--mm-surface-2) !important;
            color: var(--mm-muted) !important;
            border-color: var(--mm-border-strong) !important;
            opacity: 1 !important;
            cursor: not-allowed !important;
        }}

        /* ---- Create New Project / Investigation Tile (higher specificity than secondary btn) ---- */
        .st-key-mm_content div[class*="st-key-mm_create_tile_"] div.stButton > button,
        .st-key-mm_content div[class*="st-key-mm_create_tile_"] div.stButton > button[kind="secondary"] {{
            background-color: var(--mm-surface-2) !important;
            border: 1.5px dashed var(--mm-border-strong) !important;
            border-radius: 2px !important;
            min-height: 170px !important;
            height: 170px !important;
            width: 100% !important;
            display: flex !important;
            flex-direction: column !important;
            align-items: center !important;
            justify-content: center !important;
            color: var(--mm-text) !important;
            padding: 16px !important;
            box-shadow: none !important;
            transition: border-color 0.15s ease, background-color 0.15s ease !important;
        }}
        .st-key-mm_content div[class*="st-key-mm_create_tile_"] div.stButton > button p,
        .st-key-mm_content div[class*="st-key-mm_create_tile_"] div.stButton > button span {{
            font-size: 15px !important;
            font-weight: 600 !important;
            color: var(--mm-text) !important;
            line-height: 1.4 !important;
            text-align: center !important;
            margin: 0 !important;
        }}
        .st-key-mm_content div[class*="st-key-mm_create_tile_"] div.stButton > button::before {{
            content: "+";
            display: block;
            font-size: 40px;
            font-weight: 300;
            line-height: 1;
            color: var(--mm-accent);
            margin-bottom: 10px;
        }}
        .st-key-mm_content div[class*="st-key-mm_create_tile_"] div.stButton > button:hover {{
            border-color: var(--mm-accent) !important;
            background-color: var(--mm-info-bg) !important;
        }}
        .st-key-mm_content div[class*="st-key-mm_create_tile_"] div.stButton > button:focus-visible {{
            outline: 2px solid var(--mm-accent) !important;
            outline-offset: 2px !important;
        }}

        /* ---- Project & Investigation Cards (buttons INSIDE boundary) ---- */
        div[class*="st-key-proj_card_"],
        div[class*="st-key-inv_card_"] {{
            background-color: var(--mm-bg) !important;
            border: 1px solid var(--mm-border) !important;
            border-radius: 2px !important;
            padding: 20px !important;
            min-height: 170px !important;
            display: flex !important;
            flex-direction: column !important;
            justify-content: space-between !important;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.06) !important;
            transition: border-color 0.15s ease, box-shadow 0.15s ease !important;
            box-sizing: border-box !important;
            margin-bottom: 20px !important;
        }}
        div[class*="st-key-proj_card_"]:hover,
        div[class*="st-key-inv_card_"]:hover {{
            border-color: var(--mm-accent) !important;
            box-shadow: 0 4px 10px rgba(15, 23, 42, 0.08) !important;
        }}
        .mm-card-title {{
            font-size: 18px;
            font-weight: 600;
            color: var(--mm-text);
            margin-bottom: 6px;
            line-height: 1.3;
        }}
        .mm-card-meta {{
            font-size: 14px;
            color: var(--mm-muted);
            line-height: 1.5;
        }}

        /* ---- Inputs, Selects, Toggles, Sliders ---- */
        div[data-testid="stWidgetLabel"] label,
        div[data-testid="stWidgetLabel"] p,
        div[data-testid="stToggle"] label,
        div[data-testid="stToggle"] p,
        div[data-testid="stCheckbox"] label,
        div[data-testid="stCheckbox"] p,
        div[data-testid="stRadio"] label,
        div[data-testid="stRadio"] p {{
            color: var(--mm-text) !important;
            font-size: 14px !important;
            font-weight: 500 !important;
        }}
        div.stTextInput input,
        div.stTextArea textarea,
        div.stNumberInput input,
        div.stDateInput input,
        div[data-baseweb="input"] input {{
            background-color: var(--mm-bg) !important;
            color: var(--mm-text) !important;
            border: 1px solid var(--mm-border-strong) !important;
            font-size: 14px !important;
        }}
        div[data-baseweb="input"],
        div[data-baseweb="base-input"],
        div[data-baseweb="select"] > div {{
            background-color: var(--mm-bg) !important;
            color: var(--mm-text) !important;
            border-color: var(--mm-border-strong) !important;
        }}
        div[data-baseweb="select"] span,
        div[data-baseweb="select"] div {{
            color: var(--mm-text) !important;
            font-size: 14px !important;
        }}
        div[data-baseweb="input"]:focus-within,
        div[data-baseweb="select"] > div:focus-within {{
            border-color: var(--mm-accent) !important;
            box-shadow: 0 0 0 1px var(--mm-accent) !important;
        }}
        ul[role="listbox"], div[data-baseweb="popover"] {{
            background-color: var(--mm-bg) !important;
            color: var(--mm-text) !important;
            border: 1px solid var(--mm-border-strong) !important;
            border-radius: 2px !important;
        }}
        ul[role="listbox"] li {{
            color: var(--mm-text) !important;
            font-size: 14px !important;
        }}
        ul[role="listbox"] li:hover {{
            background-color: var(--mm-surface-2) !important;
        }}

        /* File uploader */
        div[data-testid="stFileUploader"] section {{
            background-color: var(--mm-surface) !important;
            border: 1.5px dashed var(--mm-border-strong) !important;
            padding: 16px !important;
        }}
        div[data-testid="stFileUploader"] section button {{
            background-color: var(--mm-accent) !important;
            color: #FFFFFF !important;
            border: 1px solid var(--mm-accent) !important;
            border-radius: 2px !important;
            font-size: 14px !important;
            font-weight: 500 !important;
        }}
        div[data-testid="stFileUploader"] section button *,
        div[data-testid="stFileUploader"] section button span,
        div[data-testid="stFileUploader"] section button p,
        div[data-testid="stFileUploader"] section button svg {{
            color: #FFFFFF !important;
            fill: #FFFFFF !important;
        }}
        div[data-testid="stFileUploader"] small,
        div[data-testid="stFileUploader"] span {{
            color: var(--mm-muted) !important;
            font-size: 14px !important;
        }}

        /* Expanders */
        div[data-testid="stExpander"] details {{
            background-color: var(--mm-bg) !important;
            border: 1px solid var(--mm-border) !important;
        }}
        div[data-testid="stExpander"] summary {{
            background-color: var(--mm-surface) !important;
            color: var(--mm-text) !important;
            font-weight: 600 !important;
            font-size: 14px !important;
            padding: 10px 14px !important;
        }}
        div[data-testid="stExpander"] summary * {{
            color: var(--mm-text) !important;
            fill: var(--mm-text) !important;
        }}

        /* Tabs */
        div[data-testid="stTabs"] button[role="tab"] {{
            color: var(--mm-muted) !important;
            font-size: 14px !important;
            font-weight: 500 !important;
            padding: 10px 16px !important;
            border-radius: 0 !important;
        }}
        div[data-testid="stTabs"] button[role="tab"] p {{
            color: inherit !important;
            font-size: 14px !important;
        }}
        div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {{
            color: var(--mm-accent) !important;
            font-weight: 600 !important;
            border-bottom: 2px solid var(--mm-accent) !important;
            background-color: var(--mm-surface) !important;
        }}
        div[data-testid="stTabs"] [data-baseweb="tab-border"] {{
            background-color: var(--mm-border) !important;
        }}
        div[data-testid="stTabs"] [data-baseweb="tab-highlight"] {{
            background-color: var(--mm-accent) !important;
        }}

        /* Chat bubbles */
        div[data-testid="stChatMessage"] {{
            background-color: var(--mm-surface) !important;
            border: 1px solid var(--mm-border) !important;
            border-radius: 2px !important;
            padding: 12px 16px !important;
            margin-bottom: 8px !important;
        }}

        /* Native alerts fallback */
        div[data-testid="stAlert"] {{
            background-color: var(--mm-info-bg) !important;
            color: var(--mm-info) !important;
            border: 1px solid var(--mm-border-strong) !important;
            font-size: 14px !important;
        }}
        div[data-testid="stAlert"] p {{
            color: inherit !important;
        }}

        /* ---- Reusable Component Classes ---- */
        .mm-card {{
            border: 1px solid var(--mm-border);
            background-color: var(--mm-surface);
            padding: 16px;
            border-radius: 2px;
            margin-bottom: 8px;
        }}
        .mm-stat-card {{
            border: 1px solid var(--mm-border);
            background-color: var(--mm-surface);
            padding: 16px;
            border-radius: 2px;
            margin-bottom: 16px;
        }}
        .mm-stat-label {{
            font-size: 13px;
            font-weight: 600;
            color: var(--mm-muted);
            text-transform: uppercase;
            letter-spacing: 0.04em;
            margin-bottom: 4px;
        }}
        .mm-stat-value {{
            font-size: 28px;
            font-weight: 700;
            color: var(--mm-text);
            line-height: 1.15;
        }}
        .mm-stat-sub {{
            font-size: 14px;
            color: var(--mm-muted);
            margin-top: 4px;
        }}
        .mm-chip-row {{
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin: 8px 0 16px 0;
        }}
        .mm-chip {{
            background-color: var(--mm-surface);
            border: 1px solid var(--mm-border);
            color: var(--mm-text);
            font-size: 14px;
            padding: 4px 12px;
            border-radius: 2px;
        }}
        .mm-chip strong {{
            color: var(--mm-accent);
        }}
        .mm-notice {{
            padding: 12px 16px;
            margin: 8px 0 16px 0;
            font-size: 14px;
            line-height: 1.45;
            border-radius: 2px;
        }}
        .mm-badge {{
            display: inline-block;
            padding: 2px 8px;
            font-size: 13px;
            font-weight: 600;
            border-radius: 2px;
            margin-right: 4px;
            white-space: nowrap;
        }}
        .mm-empty-state {{
            background-color: var(--mm-surface);
            border: 1px solid var(--mm-border);
            padding: 24px;
            margin: 12px 0;
            border-radius: 2px;
        }}
        .mm-empty-title {{
            font-size: 17px;
            font-weight: 600;
            color: var(--mm-text);
            margin-bottom: 6px;
        }}
        .mm-empty-hint {{
            font-size: 14px;
            color: var(--mm-muted);
        }}

        /* Scoped panels & cards */
        div[class*="st-key-res_card_"] {{
            background-color: var(--mm-surface-2) !important;
            border: 1px solid var(--mm-border-strong) !important;
            padding: 16px !important;
            margin-bottom: 16px !important;
            border-radius: 2px !important;
        }}
        div[class*="st-key-anom_card_"] {{
            background-color: var(--mm-surface) !important;
            border: 1px solid var(--mm-border) !important;
            padding: 16px !important;
            margin-bottom: 12px !important;
            border-radius: 2px !important;
        }}
        .st-key-mm_graph_filters {{
            background-color: var(--mm-surface) !important;
            border: 1px solid var(--mm-border) !important;
            padding: 16px !important;
            margin-bottom: 16px !important;
            border-radius: 2px !important;
        }}
        .st-key-mm_graph_canvas {{
            background-color: var(--mm-bg) !important;
            border: 1px solid var(--mm-border) !important;
            padding: 8px !important;
            border-radius: 2px !important;
        }}
        .st-key-mm_graph_detail {{
            background-color: var(--mm-surface) !important;
            border: 1px solid var(--mm-border) !important;
            padding: 16px !important;
            border-radius: 2px !important;
        }}
        div[class*="st-key-prov_row_"] {{
            background-color: var(--mm-surface) !important;
            border: 1px solid var(--mm-border) !important;
            padding: 14px 16px !important;
            margin-bottom: 12px !important;
            border-radius: 2px !important;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def page_header(title: str, subtitle: str = "") -> None:
    """Render a clean page header with no divider line."""
    sub_html = f'<div class="mm-page-subtitle">{html.escape(subtitle)}</div>' if subtitle else ""
    st.markdown(
        f'<div class="mm-page-header"><div class="mm-page-title">{html.escape(title)}</div>{sub_html}</div>',
        unsafe_allow_html=True,
    )


def section_title(text: str) -> None:
    """Render a consistent section heading."""
    st.markdown(f'<div class="mm-section-title">{html.escape(text)}</div>', unsafe_allow_html=True)


def stat_card(label: str, value: Any, sub: str = "") -> None:
    """Render a bordered KPI stat card."""
    sub_html = f'<div class="mm-stat-sub">{html.escape(sub)}</div>' if sub else ""
    st.markdown(
        f"""
        <div class="mm-stat-card">
            <div class="mm-stat-label">{html.escape(label)}</div>
            <div class="mm-stat-value">{html.escape(str(value))}</div>
            {sub_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def badge(text: str, kind: str = "neutral") -> str:
    """Return an HTML string for a sharp-cornered badge using CSS variables."""
    bg, fg, border = BADGE_VARS.get(kind, BADGE_VARS["neutral"])
    return (
        f'<span class="mm-badge" style="background-color:{bg};color:{fg};'
        f'border:1px solid {border};">{html.escape(text)}</span>'
    )


def info_class_badge(info_class: str) -> str:
    """Return a styled badge for a PRD information_class value."""
    label = INFO_CLASS_LABELS.get(info_class, info_class.replace("_", " ").title())
    return badge(label, info_class)


def notice(kind: str, text: str) -> None:
    """Render a high-contrast sharp-cornered notice banner using CSS variables."""
    fg, bg, border = NOTICE_VARS.get(kind, NOTICE_VARS["info"])
    st.markdown(
        f'<div class="mm-notice" style="background-color:{bg};color:{fg};border:1px solid {border};border-left:4px solid {fg};">'
        f"{html.escape(text)}</div>",
        unsafe_allow_html=True,
    )


def empty_state(
    title: str,
    hint: str,
    button: tuple[str, str, Callable[[], None]] | None = None,
) -> None:
    """Render a clean empty-state card with an optional primary action button."""
    st.markdown(
        f"""
        <div class="mm-empty-state">
            <div class="mm-empty-title">{html.escape(title)}</div>
            <div class="mm-empty-hint">{html.escape(hint)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if button is not None:
        label, key, on_click = button
        if st.button(label, key=key, type="primary"):
            on_click()
            st.rerun()
