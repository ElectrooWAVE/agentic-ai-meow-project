"""Tests for core/graph.py analytics, filters, limits, BFS, and merge overlays."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.db import init_db
from core.entities import extract_entities_and_relationships, make_entity_id
from core.graph import (
    all_simple_paths,
    build_graph,
    build_plotly_figure,
    compute_centrality,
    connected_components,
    detect_communities,
    neighbors,
    shortest_path,
)
from core.ingestion import ingest_file
from core.investigations import create_investigation
from core.projects import create_project
from core.resolution import merge_entities

SAMPLE_DIR = Path("sample_data")


@pytest.fixture()
def graph_env(tmp_path):
    """Project loaded with all 6 sample_data files and two separate investigations."""
    db_path = tmp_path / "graph_test.db"
    uploads_dir = tmp_path / "uploads"
    init_db(db_path)

    proj = create_project("Graph Case", db_path=db_path)
    pid = proj["project_id"]
    for fname in ("people.csv", "accounts.csv", "transactions.csv", "phones.json", "devices.json", "complaints.json"):
        ingest_file(pid, (SAMPLE_DIR / fname).read_bytes(), fname, db_path=db_path, uploads_dir=uploads_dir)
    extract_entities_and_relationships(pid, db_path=db_path)

    inv_a = create_investigation(pid, "Inv A", db_path=db_path)
    inv_b = create_investigation(pid, "Inv B", db_path=db_path)
    return {
        "db_path": db_path,
        "project_id": pid,
        "inv_a": inv_a["investigation_id"],
        "inv_b": inv_b["investigation_id"],
    }


def test_planted_three_hop_path_found(graph_env):
    """The planted 3-hop path PER-001 -> ACC-101 -> ACC-109 -> PER-009 is discovered."""
    G, meta = build_graph(graph_env["project_id"], project_wide=True, db_path=graph_env["db_path"])
    assert meta["truncated"] is False

    start = make_entity_id("Person", "PER-001")
    end = make_entity_id("Person", "PER-009")

    sp = shortest_path(G, start, end, direction="both")
    assert sp == [
        make_entity_id("Person", "PER-001"),
        make_entity_id("Account", "ACC-101"),
        make_entity_id("Account", "ACC-109"),
        make_entity_id("Person", "PER-009"),
    ]

    simples = all_simple_paths(G, start, end, max_depth=5, limit=10, direction="both")
    assert sp in simples


def test_direction_and_type_filters_return_correct_edges(graph_env):
    """BFS direction filter and entity/relationship type filters return exact matching edges."""
    pid = graph_env["project_id"]
    db_path = graph_env["db_path"]

    # Relationship type filter
    G_tx, _ = build_graph(pid, project_wide=True, relationship_types=["transferred_to"], db_path=db_path)
    assert all(d["relationship_type"] == "transferred_to" for _, _, d in G_tx.edges(data=True))
    assert G_tx.number_of_edges() == 15

    # Entity type filter
    G_pa, _ = build_graph(pid, project_wide=True, entity_types=["Person", "Account"], db_path=db_path)
    assert all(d["entity_type"] in {"Person", "Account"} for _, d in G_pa.nodes(data=True))

    # Direction filter on ACC-101 (owns incoming from PER-001, transferred_to outgoing to ACC-102/ACC-109, incoming from ACC-110)
    acc101 = make_entity_id("Account", "ACC-101")
    out_nb = neighbors(G_tx, acc101, depth=1, direction="outgoing")
    in_nb = neighbors(G_tx, acc101, depth=1, direction="incoming")
    assert all(e["from"] == acc101 for e in out_nb["edges"])
    assert all(e["to"] == acc101 for e in in_nb["edges"])
    assert make_entity_id("Account", "ACC-109") in out_nb["nodes"]
    assert make_entity_id("Account", "ACC-110") in in_nb["nodes"]

    # Depth > 4 works without artificial cap
    deep = neighbors(G_pa, make_entity_id("Person", "PER-001"), depth=6, direction="both")
    assert len(deep["nodes"]) >= 5
    assert max(deep["distances"].values()) <= 6


def test_caps_trigger_warnings(graph_env):
    """Exceeding max_nodes or max_edges truncates and emits a 'narrow your search' warning."""
    pid = graph_env["project_id"]
    db_path = graph_env["db_path"]

    G_n, meta_n = build_graph(pid, project_wide=True, max_nodes=5, max_edges=100, db_path=db_path)
    assert meta_n["truncated"] is True
    assert G_n.number_of_nodes() == 5
    assert any("narrow your search" in w.lower() for w in meta_n["warnings"])

    G_e, meta_e = build_graph(pid, project_wide=True, max_nodes=300, max_edges=5, db_path=db_path)
    assert meta_e["truncated"] is True
    assert G_e.number_of_edges() == 5
    assert any("narrow your search" in w.lower() for w in meta_e["warnings"])


def test_merge_changes_graph_only_for_its_investigation(graph_env):
    """A merge in Inv A alters Inv A's graph, while Inv B and project-wide remain unchanged."""
    pid = graph_env["project_id"]
    db_path = graph_env["db_path"]
    inv_a = graph_env["inv_a"]
    inv_b = graph_env["inv_b"]

    p1 = make_entity_id("Person", "PER-001")
    p2 = make_entity_id("Person", "PER-002")
    merge = merge_entities(inv_a, [p1, p2], db_path=db_path)
    mid = merge["merged_entity_id"]

    G_a, meta_a = build_graph(pid, investigation_id=inv_a, project_wide=False, db_path=db_path)
    G_b, meta_b = build_graph(pid, investigation_id=inv_b, project_wide=False, db_path=db_path)
    G_all, meta_all = build_graph(pid, investigation_id=inv_a, project_wide=True, db_path=db_path)

    assert meta_a["applied_merges_count"] == 1
    assert mid in G_a and p1 not in G_a and p2 not in G_a

    assert meta_b["applied_merges_count"] == 0
    assert mid not in G_b and p1 in G_b and p2 in G_b

    assert meta_all["applied_merges_count"] == 0
    assert mid not in G_all and p1 in G_all and p2 in G_all


def test_communities_centrality_and_plotly_figure(graph_env):
    """Connected components, communities, centrality (incl. sampled), and Plotly figure succeed."""
    G, _ = build_graph(graph_env["project_id"], project_wide=True, db_path=graph_env["db_path"])
    comps = connected_components(G)
    assert len(comps) >= 1

    node_to_comm, comms = detect_communities(G)
    assert len(node_to_comm) == G.number_of_nodes()
    assert len(comms) >= 1

    # Force betweenness sampling path via low threshold
    rows = compute_centrality(G, betweenness_k_threshold=5, betweenness_k=10)
    assert len(rows) == G.number_of_nodes()
    assert {"entity_id", "degree", "betweenness", "closeness", "community"}.issubset(rows[0].keys())

    fig = build_plotly_figure(G, highlight_path=[make_entity_id("Person", "PER-001"), make_entity_id("Account", "ACC-101")])
    assert len(fig.data) >= 2
