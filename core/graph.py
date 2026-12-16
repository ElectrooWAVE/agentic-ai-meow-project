"""NetworkX graph construction, BFS exploration, analytics, and Plotly visualization."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any

import networkx as nx
import plotly.graph_objects as go

from core.entities import list_entities
from core.relationships import list_relationships
from core.resolution import get_effective_entities

DEFAULT_MAX_NODES = 300
DEFAULT_MAX_EDGES = 1000
BETWEENNESS_SAMPLING_THRESHOLD = 150

ENTITY_TYPE_COLORS: dict[str, str] = {
    "Person": "#2C3E50",
    "Account": "#1F77B4",
    "Phone": "#2CA02C",
    "Device": "#D97706",
    "IPAddress": "#7C3AED",
    "Complaint": "#DC2626",
    "Organisation": "#0F766E",
}
_DEFAULT_NODE_COLOR = "#64748B"


def _to_simple_undirected(G: nx.MultiDiGraph) -> nx.Graph:
    """Project a MultiDiGraph into a simple undirected Graph for analytics."""
    UG = nx.Graph()
    for nid, data in G.nodes(data=True):
        UG.add_node(nid, **data)
    for u, v, data in G.edges(data=True):
        if u == v:
            continue
        if UG.has_edge(u, v):
            UG[u][v]["weight"] = UG[u][v].get("weight", 1) + 1
        else:
            UG.add_edge(u, v, weight=1)
    return UG


def build_graph(
    project_id: str,
    investigation_id: str | None = None,
    *,
    project_wide: bool = False,
    entity_types: list[str] | set[str] | None = None,
    relationship_types: list[str] | set[str] | None = None,
    max_nodes: int = DEFAULT_MAX_NODES,
    max_edges: int = DEFAULT_MAX_EDGES,
    db_path: str | Path | None = None,
) -> tuple[nx.MultiDiGraph, dict[str, Any]]:
    """Build a NetworkX MultiDiGraph with optional investigation merge overlay and limits."""
    use_overlay = bool(investigation_id) and not project_wide

    if use_overlay:
        raw_entities = get_effective_entities(investigation_id, db_path=db_path)
    else:
        raw_entities = list_entities(project_id, limit=10000, db_path=db_path)

    member_to_effective: dict[str, str] = {}
    applied_merges = 0
    for ent in raw_entities:
        if ent.get("is_merged"):
            applied_merges += 1
            for member_id in ent.get("member_entity_ids", []):
                member_to_effective[member_id] = ent["entity_id"]
        else:
            member_to_effective[ent["entity_id"]] = ent["entity_id"]

    allowed_etypes = {t for t in entity_types} if entity_types else None
    allowed_rtypes = {t.strip().lower() for t in relationship_types} if relationship_types else None

    filtered_entities = [
        e for e in raw_entities if allowed_etypes is None or e["entity_type"] in allowed_etypes
    ]
    total_nodes_available = len(filtered_entities)

    warnings: list[str] = []
    truncated = False
    if total_nodes_available > max_nodes:
        truncated = True
        warnings.append(
            f"Graph exceeds max_nodes limit ({total_nodes_available} > {max_nodes}). "
            "Please narrow your search or increase the limit."
        )
        filtered_entities = filtered_entities[:max_nodes]

    G = nx.MultiDiGraph()
    for ent in filtered_entities:
        G.add_node(
            ent["entity_id"],
            entity_id=ent["entity_id"],
            name=ent["name"],
            entity_type=ent["entity_type"],
            is_merged=bool(ent.get("is_merged", False)),
            member_entity_ids=ent.get("member_entity_ids", [ent["entity_id"]]),
            attributes=ent.get("attributes", {}),
        )

    raw_rels = list_relationships(project_id, limit=50000, db_path=db_path)
    eligible_edges: list[tuple[str, str, dict[str, Any]]] = []
    for rel in raw_rels:
        rtype = rel["relationship_type"].strip().lower()
        if allowed_rtypes is not None and rtype not in allowed_rtypes:
            continue
        src = member_to_effective.get(rel["source_entity_id"], rel["source_entity_id"])
        tgt = member_to_effective.get(rel["target_entity_id"], rel["target_entity_id"])
        if src == tgt:
            continue
        if src not in G or tgt not in G:
            continue
        eligible_edges.append((src, tgt, rel))

    total_edges_available = len(eligible_edges)
    if total_edges_available > max_edges:
        truncated = True
        warnings.append(
            f"Graph exceeds max_edges limit ({total_edges_available} > {max_edges}). "
            "Please narrow your search or increase the limit."
        )
        eligible_edges = eligible_edges[:max_edges]

    for src, tgt, rel in eligible_edges:
        G.add_edge(
            src,
            tgt,
            key=rel["relationship_id"],
            relationship_id=rel["relationship_id"],
            relationship_type=rel["relationship_type"],
            direction=rel["direction"],
            creation_method=rel["creation_method"],
            event_timestamp=rel.get("event_timestamp") or "",
            attributes=rel.get("attributes", {}),
            source_record_id=rel.get("source_record_id"),
        )

    meta = {
        "project_wide": project_wide or not use_overlay,
        "applied_merges_count": applied_merges,
        "total_nodes_available": total_nodes_available,
        "total_edges_available": total_edges_available,
        "node_count": G.number_of_nodes(),
        "edge_count": G.number_of_edges(),
        "max_nodes": max_nodes,
        "max_edges": max_edges,
        "truncated": truncated,
        "warnings": warnings,
    }
    return G, meta


def neighbors(
    G: nx.MultiDiGraph,
    entity_id: str,
    depth: int = 1,
    direction: str = "both",
) -> dict[str, Any]:
    """BFS neighborhood expansion using a visited set so nodes are never reprocessed.

    Supports any positive ``depth`` (no arbitrary cap of 4) and ``direction`` in
    ('incoming', 'outgoing', 'both').
    """
    if direction not in ("incoming", "outgoing", "both"):
        raise ValueError("direction must be 'incoming', 'outgoing', or 'both'.")
    if entity_id not in G:
        return {"nodes": set(), "distances": {}, "edges": []}

    target_depth = max(0, int(depth))
    visited: set[str] = {entity_id}
    distances: dict[str, int] = {entity_id: 0}
    queue: deque[tuple[str, int]] = deque([(entity_id, 0)])
    edges_seen: set[str] = set()
    collected_edges: list[dict[str, Any]] = []

    while queue:
        current, dist = queue.popleft()
        if dist >= target_depth:
            continue

        candidates: list[tuple[str, str, str, dict[str, Any]]] = []
        if direction in ("outgoing", "both"):
            for u, v, k, data in G.out_edges(current, keys=True, data=True):
                candidates.append((v, u, v, {**data, "from": u, "to": v, "key": k}))
        if direction in ("incoming", "both"):
            for u, v, k, data in G.in_edges(current, keys=True, data=True):
                candidates.append((u, u, v, {**data, "from": u, "to": v, "key": k}))

        for nxt, u, v, edata in candidates:
            ekey = f"{u}:{edata['key']}:{v}"
            if ekey not in edges_seen:
                edges_seen.add(ekey)
                collected_edges.append(edata)
            if nxt not in visited:
                visited.add(nxt)
                distances[nxt] = dist + 1
                queue.append((nxt, dist + 1))

    return {"nodes": visited, "distances": distances, "edges": collected_edges}


def _view_for_direction(G: nx.MultiDiGraph, direction: str) -> nx.Graph | nx.DiGraph:
    if direction == "both":
        return _to_simple_undirected(G)
    if direction == "incoming":
        return nx.DiGraph(G).reverse(copy=False)
    return nx.DiGraph(G)


def shortest_path(
    G: nx.MultiDiGraph,
    source_id: str,
    target_id: str,
    *,
    direction: str = "both",
) -> list[str]:
    """Return shortest path node IDs between two entities, or empty list if none."""
    if source_id not in G or target_id not in G:
        return []
    view = _view_for_direction(G, direction)
    try:
        return list(nx.shortest_path(view, source=source_id, target=target_id))
    except nx.NetworkXNoPath:
        return []


def all_simple_paths(
    G: nx.MultiDiGraph,
    source_id: str,
    target_id: str,
    *,
    max_depth: int = 6,
    limit: int = 25,
    direction: str = "both",
) -> list[list[str]]:
    """Return up to ``limit`` simple paths up to ``max_depth`` hops."""
    if source_id not in G or target_id not in G or max_depth < 1:
        return []
    view = _view_for_direction(G, direction)
    paths: list[list[str]] = []
    for path in nx.all_simple_paths(view, source=source_id, target=target_id, cutoff=int(max_depth)):
        paths.append(list(path))
        if len(paths) >= limit:
            break
    return paths


def connected_components(G: nx.MultiDiGraph) -> list[set[str]]:
    """Return undirected connected components sorted largest first."""
    UG = _to_simple_undirected(G)
    comps = [set(c) for c in nx.connected_components(UG)]
    comps.sort(key=len, reverse=True)
    return comps


def detect_communities(G: nx.MultiDiGraph) -> tuple[dict[str, int], list[set[str]]]:
    """Detect communities using greedy modularity on the undirected projection."""
    UG = _to_simple_undirected(G)
    if UG.number_of_nodes() == 0:
        return {}, []
    if UG.number_of_edges() == 0:
        comms = [{n} for n in UG.nodes()]
    else:
        comms = [set(c) for c in nx.community.greedy_modularity_communities(UG)]
        comms.sort(key=len, reverse=True)
    node_to_comm: dict[str, int] = {}
    for cid, comm in enumerate(comms):
        for nid in comm:
            node_to_comm[nid] = cid
    return node_to_comm, comms


def compute_centrality(
    G: nx.MultiDiGraph,
    *,
    betweenness_k_threshold: int = BETWEENNESS_SAMPLING_THRESHOLD,
    betweenness_k: int = 50,
) -> list[dict[str, Any]]:
    """Compute degree, betweenness (sampled above threshold), closeness, and community ID."""
    UG = _to_simple_undirected(G)
    n = UG.number_of_nodes()
    if n == 0:
        return []

    deg = nx.degree_centrality(UG)
    k = min(betweenness_k, n) if n > betweenness_k_threshold else None
    btw = nx.betweenness_centrality(UG, k=k, seed=42) if k is not None else nx.betweenness_centrality(UG)
    clo = nx.closeness_centrality(UG)
    node_to_comm, _ = detect_communities(G)

    rows: list[dict[str, Any]] = []
    for nid, data in G.nodes(data=True):
        rows.append(
            {
                "entity_id": nid,
                "name": data.get("name", nid),
                "entity_type": data.get("entity_type", ""),
                "degree": round(float(deg.get(nid, 0.0)), 4),
                "betweenness": round(float(btw.get(nid, 0.0)), 4),
                "closeness": round(float(clo.get(nid, 0.0)), 4),
                "community": int(node_to_comm.get(nid, -1)),
                "is_merged": bool(data.get("is_merged", False)),
            }
        )
    rows.sort(key=lambda r: (-r["degree"], -r["betweenness"], r["name"]))
    return rows


def build_plotly_figure(
    G: nx.MultiDiGraph,
    *,
    visible_nodes: set[str] | None = None,
    highlight_path: list[str] | None = None,
) -> go.Figure:
    """Create an interactive Plotly network figure coloured by entity type."""
    if visible_nodes is not None:
        sub = G.subgraph([n for n in visible_nodes if n in G]).copy()
    else:
        sub = G

    fig = go.Figure()
    if sub.number_of_nodes() == 0:
        fig.update_layout(
            plot_bgcolor="#FFFFFF",
            paper_bgcolor="#FFFFFF",
            xaxis={"visible": False},
            yaxis={"visible": False},
            annotations=[
                {
                    "text": "No entities to display for the current filters.",
                    "showarrow": False,
                    "font": {"size": 14, "color": "#616E7C"},
                }
            ],
            margin={"l": 10, "r": 10, "t": 10, "b": 10},
            height=480,
        )
        return fig

    UG = _to_simple_undirected(sub)
    pos = nx.spring_layout(UG, seed=42, k=0.75)

    path_edges: set[tuple[str, str]] = set()
    if highlight_path and len(highlight_path) >= 2:
        for i in range(len(highlight_path) - 1):
            a, b = highlight_path[i], highlight_path[i + 1]
            path_edges.add((a, b))
            path_edges.add((b, a))

    # Edges (aggregate hover text per node pair for crisp rendering)
    edge_x: list[float | None] = []
    edge_y: list[float | None] = []
    mid_x: list[float] = []
    mid_y: list[float] = []
    mid_text: list[str] = []
    hl_x: list[float | None] = []
    hl_y: list[float | None] = []

    pair_labels: dict[tuple[str, str], list[str]] = {}
    for u, v, data in sub.edges(data=True):
        label = data.get("relationship_type", "linked")
        attrs = data.get("attributes") or {}
        if attrs.get("amount") not in (None, ""):
            label += f" ({attrs['amount']})"
        if data.get("creation_method") == "inferred":
            label += " [inferred]"
        pair_labels.setdefault((u, v), []).append(label)

    for (u, v), labels in pair_labels.items():
        x0, y0 = pos[u]
        x1, y1 = pos[v]
        if (u, v) in path_edges:
            hl_x.extend([x0, x1, None])
            hl_y.extend([y0, y1, None])
        else:
            edge_x.extend([x0, x1, None])
            edge_y.extend([y0, y1, None])
        mid_x.append((x0 + x1) / 2.0)
        mid_y.append((y0 + y1) / 2.0)
        u_name = sub.nodes[u].get("name", u)
        v_name = sub.nodes[v].get("name", v)
        summary = f"{u_name} → {v_name}: " + "; ".join(labels[:5])
        if len(labels) > 5:
            summary += f" (+{len(labels) - 5} more)"
        mid_text.append(summary)

    if edge_x:
        fig.add_trace(
            go.Scatter(
                x=edge_x,
                y=edge_y,
                line={"width": 1.2, "color": "#9AA5B1"},
                hoverinfo="none",
                mode="lines",
                name="Relationships",
                showlegend=False,
            )
        )
    if hl_x:
        fig.add_trace(
            go.Scatter(
                x=hl_x,
                y=hl_y,
                line={"width": 3.0, "color": "#DC2626"},
                hoverinfo="none",
                mode="lines",
                name="Highlighted Path",
            )
        )
    if mid_x:
        fig.add_trace(
            go.Scatter(
                x=mid_x,
                y=mid_y,
                mode="markers",
                marker={"size": 8, "color": "rgba(0,0,0,0)"},
                hoverinfo="text",
                hovertext=mid_text,
                showlegend=False,
            )
        )

    # Nodes grouped by entity_type for legend & colour coding
    by_type: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for nid, data in sub.nodes(data=True):
        by_type.setdefault(data.get("entity_type", "Other"), []).append((nid, data))

    hl_nodes = set(highlight_path or [])
    for etype, items in sorted(by_type.items()):
        color = ENTITY_TYPE_COLORS.get(etype, _DEFAULT_NODE_COLOR)
        xs = [pos[nid][0] for nid, _ in items]
        ys = [pos[nid][1] for nid, _ in items]
        texts = [d.get("name", nid) for nid, d in items]
        hovers = [
            f"<b>{d.get('name', nid)}</b><br>Type: {etype}<br>ID: {nid}"
            + ("<br><i>Merged entity</i>" if d.get("is_merged") else "")
            for nid, d in items
        ]
        sizes = [20 if nid in hl_nodes else 15 for nid, _ in items]
        line_widths = [2.5 if nid in hl_nodes else 1.0 for nid, _ in items]
        fig.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="markers+text",
                name=etype,
                text=texts,
                textposition="top center",
                textfont={"size": 10, "color": "#1F2933"},
                hoverinfo="text",
                hovertext=hovers,
                marker={
                    "size": sizes,
                    "color": color,
                    "line": {"width": line_widths, "color": "#DC2626" if any(n in hl_nodes for n, _ in items) else "#FFFFFF"},
                },
            )
        )

    fig.update_layout(
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        hovermode="closest",
        xaxis={"showgrid": False, "zeroline": False, "showticklabels": False},
        yaxis={"showgrid": False, "zeroline": False, "showticklabels": False},
        margin={"l": 10, "r": 10, "t": 20, "b": 10},
        height=540,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.01, "xanchor": "left", "x": 0},
    )
    return fig
