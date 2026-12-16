"""Safe, bounded investigative tools exposed to the AI agent.

All tools are read-only except ``save_finding`` (which strictly saves as
``ai_hypothesis``) and ``generate_report``. There are NO merge or unmerge tools.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from core.anomalies import (
    INDICATOR_DISCLAIMER,
    detect_anomalies,
    find_cross_investigation_links as _find_cross_links,
)
from core.db import get_conn, new_id, utc_now
from core.entities import get_entity as _get_entity, list_entities
from core.graph import build_graph, neighbors as _neighbors, shortest_path as _shortest_path
from core.provenance import get_entity_provenance, get_source_record as _get_source_record

_ID_TOKEN_PATTERN = re.compile(
    r"\b(?:srcrec|srcfile|note|fnd|anom|rpt|mrg|inv|proj)_[a-f0-9]{8,16}\b|\b[a-f0-9]{16}\b"
)

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_entities",
            "description": "Search entities project-wide by name, ID, or attribute text. Labels which investigation each hit belongs to.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search text"},
                    "type": {"type": "string", "description": "Optional entity type filter (e.g. Person, Account)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_entity",
            "description": "Retrieve full details, attributes, provenance IDs, and investigation links for one entity.",
            "parameters": {
                "type": "object",
                "properties": {"entity_id": {"type": "string", "description": "Entity ID"}},
                "required": ["entity_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_neighbors",
            "description": "Traverse neighboring entities and relationships from an entity using BFS.",
            "parameters": {
                "type": "object",
                "properties": {
                    "entity_id": {"type": "string", "description": "Starting entity ID"},
                    "depth": {"type": "integer", "description": "Traversal depth (default 1)"},
                    "direction": {"type": "string", "enum": ["both", "outgoing", "incoming"]},
                },
                "required": ["entity_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_path",
            "description": "Find the shortest path between two entities project-wide.",
            "parameters": {
                "type": "object",
                "properties": {
                    "a": {"type": "string", "description": "Source entity ID"},
                    "b": {"type": "string", "description": "Target entity ID"},
                    "max_depth": {"type": "integer", "description": "Maximum hop depth (default 6)"},
                },
                "required": ["a", "b"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_source_record",
            "description": "Fetch an original imported source record by source_record_id.",
            "parameters": {
                "type": "object",
                "properties": {"record_id": {"type": "string", "description": "Source record ID (srcrec_...)"}},
                "required": ["record_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_notes",
            "description": "Retrieve analyst notes linked to an entity. Analyst notes are unverified assumptions, not source evidence.",
            "parameters": {
                "type": "object",
                "properties": {"entity_id": {"type": "string", "description": "Entity ID"}},
                "required": ["entity_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_anomaly_scan",
            "description": "Run anomaly detection. Results are analytical indicators, not proof.",
            "parameters": {
                "type": "object",
                "properties": {"scope": {"type": "string", "enum": ["project", "investigation"]}},
                "required": ["scope"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_cross_investigation_links",
            "description": "Find which investigations reference a given entity across the whole project.",
            "parameters": {
                "type": "object",
                "properties": {"entity_id": {"type": "string", "description": "Entity ID"}},
                "required": ["entity_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_finding",
            "description": "Save an AI Hypothesis finding referencing supporting IDs and explicit uncertainty. Always saved as ai_hypothesis.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "explanation": {"type": "string"},
                    "entity_ids": {"type": "array", "items": {"type": "string"}},
                    "relationship_ids": {"type": "array", "items": {"type": "string"}},
                    "record_ids": {"type": "array", "items": {"type": "string"}},
                    "uncertainty": {"type": "string"},
                },
                "required": ["title", "explanation", "entity_ids", "relationship_ids", "record_ids", "uncertainty"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_report",
            "description": "Generate a draft investigative report record from an AI conversation.",
            "parameters": {
                "type": "object",
                "properties": {"conversation_id": {"type": "string"}},
                "required": ["conversation_id"],
            },
        },
    },
]

TOOL_NAMES = {t["function"]["name"] for t in TOOL_SCHEMAS}
_TOOL_SCHEMA_MAP = {t["function"]["name"]: t["function"]["parameters"] for t in TOOL_SCHEMAS}


def extract_ids_from_text(text: str) -> set[str]:
    """Extract ID-like tokens from text for citation verification."""
    return set(_ID_TOKEN_PATTERN.findall(str(text or "")))


def extract_known_ids(obj: Any) -> set[str]:
    """Recursively collect all ID strings present in a tool result payload."""
    found: set[str] = set()
    if isinstance(obj, str):
        found.update(extract_ids_from_text(obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k.endswith("_id") and isinstance(v, str) and v.strip():
                found.add(v.strip())
            elif k.endswith("_ids") and isinstance(v, list):
                for item in v:
                    if isinstance(item, str) and item.strip():
                        found.add(item.strip())
            else:
                found.update(extract_known_ids(v))
    elif isinstance(obj, list):
        for item in obj:
            found.update(extract_known_ids(item))
    return found


def _validate_args(tool_name: str, args: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Validate tool arguments against the declared JSON schema."""
    if tool_name not in _TOOL_SCHEMA_MAP:
        return None, f"Unknown or disallowed tool '{tool_name}'. Note: merge and unmerge tools do not exist."
    if not isinstance(args, dict):
        return None, f"Arguments for '{tool_name}' must be a JSON object."

    schema = _TOOL_SCHEMA_MAP[tool_name]
    required = schema.get("required", [])
    missing = [k for k in required if k not in args or args[k] is None or (isinstance(args[k], str) and not args[k].strip())]
    if missing:
        return None, f"Missing required argument(s) for '{tool_name}': {', '.join(missing)}."

    props = schema.get("properties", {})
    for key, val in args.items():
        if key not in props:
            continue
        expected = props[key].get("type")
        if expected == "string" and not isinstance(val, str):
            return None, f"Argument '{key}' for '{tool_name}' must be a string."
        if expected == "integer" and (not isinstance(val, int) or isinstance(val, bool)):
            return None, f"Argument '{key}' for '{tool_name}' must be an integer."
        if expected == "array" and not isinstance(val, list):
            return None, f"Argument '{key}' for '{tool_name}' must be a list."
        enum = props[key].get("enum")
        if enum and val not in enum:
            return None, f"Argument '{key}' for '{tool_name}' must be one of {enum}."
    return args, None


def _get_investigation_name(investigation_id: str | None, *, db_path: str | Path | None = None) -> str:
    if not investigation_id:
        return ""
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT name FROM investigations WHERE investigation_id = ?",
            (investigation_id,),
        ).fetchone()
    return str(row["name"]) if row else investigation_id


def execute_tool(
    tool_name: str,
    raw_args: dict[str, Any] | str,
    *,
    project_id: str,
    investigation_id: str,
    analyst_label: str = "ai_agent",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate and execute one investigative tool, returning a JSON-serializable dict."""
    if isinstance(raw_args, str):
        try:
            parsed_args = json.loads(raw_args) if raw_args.strip() else {}
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"Invalid JSON arguments for '{tool_name}': {exc.msg}"}
    else:
        parsed_args = raw_args

    args, err = _validate_args(tool_name, parsed_args)
    if err or args is None:
        return {"ok": False, "error": err or "Invalid arguments."}

    selected_inv_name = _get_investigation_name(investigation_id, db_path=db_path)

    try:
        if tool_name == "search_entities":
            hits = list_entities(
                project_id,
                entity_type=args.get("type"),
                search=args["query"],
                limit=50,
                db_path=db_path,
            )
            results = []
            for e in hits:
                cross = _find_cross_links(e["entity_id"], project_id=project_id, db_path=db_path)
                results.append(
                    {
                        "entity_id": e["entity_id"],
                        "name": e["name"],
                        "entity_type": e["entity_type"],
                        "source_record_ids": cross.get("source_record_ids", []),
                        "investigations": cross.get("investigations", []),
                        "in_selected_investigation": (
                            selected_inv_name in cross.get("investigations", [])
                            or bool(e.get("attributes", {}).get("case_ref"))
                        ),
                        "information_class": e["information_class"],
                    }
                )
            return {
                "ok": True,
                "tool": tool_name,
                "selected_investigation_id": investigation_id,
                "selected_investigation_name": selected_inv_name,
                "count": len(results),
                "results": results,
            }

        if tool_name == "get_entity":
            ent = _get_entity(args["entity_id"], db_path=db_path)
            if ent is None or ent["project_id"] != project_id:
                return {"ok": False, "error": f"Entity not found in project: {args['entity_id']}"}
            cross = _find_cross_links(ent["entity_id"], project_id=project_id, db_path=db_path)
            return {
                "ok": True,
                "tool": tool_name,
                "entity_id": ent["entity_id"],
                "name": ent["name"],
                "entity_type": ent["entity_type"],
                "attributes": {k: v for k, v in ent["attributes"].items() if not k.startswith("_")},
                "source_record_ids": cross.get("source_record_ids", []),
                "investigations": cross.get("investigations", []),
                "selected_investigation_id": investigation_id,
                "information_class": ent["information_class"],
            }

        if tool_name == "get_neighbors":
            G, _ = build_graph(project_id, project_wide=True, max_nodes=2000, max_edges=5000, db_path=db_path)
            depth = max(1, int(args.get("depth", 1)))
            direction = args.get("direction", "both")
            nb = _neighbors(G, args["entity_id"], depth=depth, direction=direction)
            nodes = [
                {
                    "entity_id": nid,
                    "name": G.nodes[nid].get("name", nid),
                    "entity_type": G.nodes[nid].get("entity_type", ""),
                    "distance": nb["distances"][nid],
                }
                for nid in sorted(nb["nodes"])
            ]
            edges = [
                {
                    "relationship_id": e.get("relationship_id"),
                    "from": e.get("from"),
                    "to": e.get("to"),
                    "relationship_type": e.get("relationship_type"),
                    "creation_method": e.get("creation_method"),
                    "source_record_id": e.get("source_record_id"),
                }
                for e in nb["edges"][:100]
            ]
            return {
                "ok": True,
                "tool": tool_name,
                "selected_investigation_id": investigation_id,
                "node_count": len(nodes),
                "nodes": nodes[:100],
                "edges": edges,
            }

        if tool_name == "find_path":
            G, _ = build_graph(project_id, project_wide=True, max_nodes=2000, max_edges=5000, db_path=db_path)
            sp = _shortest_path(G, args["a"], args["b"], direction="both")
            max_depth = int(args.get("max_depth", 6))
            if sp and (len(sp) - 1) > max_depth:
                sp = []
            steps = []
            for i in range(len(sp) - 1):
                u, v = sp[i], sp[i + 1]
                edge_data = G.get_edge_data(u, v) or G.get_edge_data(v, u) or {}
                first_edge = next(iter(edge_data.values()), {})
                steps.append(
                    {
                        "from_entity_id": u,
                        "from_name": G.nodes[u].get("name", u),
                        "to_entity_id": v,
                        "to_name": G.nodes[v].get("name", v),
                        "relationship_id": first_edge.get("relationship_id"),
                        "relationship_type": first_edge.get("relationship_type"),
                        "source_record_id": first_edge.get("source_record_id"),
                    }
                )
            return {
                "ok": True,
                "tool": tool_name,
                "found": bool(sp),
                "hops": max(0, len(sp) - 1),
                "path_entity_ids": sp,
                "steps": steps,
                "selected_investigation_id": investigation_id,
            }

        if tool_name == "get_source_record":
            rec = _get_source_record(args["record_id"], db_path=db_path)
            if rec is None or rec["project_id"] != project_id:
                return {"ok": False, "error": f"Source record not found in project: {args['record_id']}"}
            return {
                "ok": True,
                "tool": tool_name,
                "source_record_id": rec["source_record_id"],
                "filename": rec["filename"],
                "row_ref": rec["row_ref"],
                "sha256": rec["sha256"],
                "information_class": rec["information_class"],
                "raw": rec["raw"],
            }

        if tool_name == "get_notes":
            with get_conn(db_path) as conn:
                rows = conn.execute(
                    """
                    SELECT note_id, investigation_id, entity_id, analyst_label,
                           content, information_class, created_at
                    FROM analyst_notes
                    WHERE project_id = ? AND entity_id = ?
                    ORDER BY created_at DESC
                    """,
                    (project_id, args["entity_id"]),
                ).fetchall()
            notes = [
                {
                    **dict(r),
                    "unverified_warning": "Analyst note — unverified assumption, NOT source evidence.",
                    "in_selected_investigation": r["investigation_id"] == investigation_id,
                }
                for r in rows
            ]
            return {"ok": True, "tool": tool_name, "count": len(notes), "notes": notes}

        if tool_name == "run_anomaly_scan":
            anomalies = detect_anomalies(
                project_id,
                investigation_id=investigation_id if args["scope"] == "investigation" else None,
                log_audit=False,
                db_path=db_path,
            )
            return {
                "ok": True,
                "tool": tool_name,
                "scope": args["scope"],
                "disclaimer": INDICATOR_DISCLAIMER,
                "count": len(anomalies),
                "anomalies": anomalies[:25],
            }

        if tool_name == "find_cross_investigation_links":
            info = _find_cross_links(args["entity_id"], project_id=project_id, db_path=db_path)
            return {
                "ok": True,
                "tool": tool_name,
                "selected_investigation_id": investigation_id,
                "selected_investigation_name": selected_inv_name,
                **info,
            }

        if tool_name == "save_finding":
            finding_id = new_id("fnd")
            created_at = utc_now()
            # Strictly forced to ai_hypothesis — never verified_finding!
            with get_conn(db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO findings (
                        finding_id, project_id, investigation_id, title, summary,
                        supporting_entity_ids_json, supporting_relationship_ids_json,
                        source_record_ids_json, uncertainty_notes, analyst_label,
                        information_class, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ai_hypothesis', ?)
                    """,
                    (
                        finding_id,
                        project_id,
                        investigation_id,
                        args["title"].strip(),
                        args["explanation"].strip(),
                        json.dumps(args["entity_ids"]),
                        json.dumps(args["relationship_ids"]),
                        json.dumps(args["record_ids"]),
                        args["uncertainty"].strip(),
                        analyst_label,
                        created_at,
                    ),
                )
            return {
                "ok": True,
                "tool": tool_name,
                "finding_id": finding_id,
                "information_class": "ai_hypothesis",
                "selected_investigation_id": investigation_id,
            }

        if tool_name == "generate_report":
            conv_id = args["conversation_id"]
            with get_conn(db_path) as conn:
                msgs = conn.execute(
                    "SELECT role, content, information_class, created_at FROM ai_messages WHERE conversation_id = ? ORDER BY rowid ASC",
                    (conv_id,),
                ).fetchall()
                if not msgs:
                    return {"ok": False, "error": f"No messages found for conversation_id '{conv_id}'."}
                report_id = new_id("rpt")
                md_lines = [f"# Draft Investigative Report ({report_id})", ""]
                for m in msgs:
                    md_lines.append(f"**{m['role'].upper()}** (`{m['information_class']}`, {m['created_at']}):")
                    md_lines.append(m["content"])
                    md_lines.append("")
                md = "\n".join(md_lines)
                conn.execute(
                    """
                    INSERT INTO reports (
                        report_id, project_id, investigation_id, title,
                        question, content_markdown, analyst_label, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report_id,
                        project_id,
                        investigation_id,
                        f"AI Report Draft ({conv_id})",
                        msgs[0]["content"][:200],
                        md,
                        analyst_label,
                        utc_now(),
                    ),
                )
            return {"ok": True, "tool": tool_name, "report_id": report_id, "conversation_id": conv_id}

    except Exception as exc:
        return {"ok": False, "error": f"Tool '{tool_name}' failed: {exc}"}

    return {"ok": False, "error": f"Unhandled tool: {tool_name}"}
