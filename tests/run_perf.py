"""Performance benchmark at 1k, 10k, and 50k synthetic records -> perf_results.md."""

from __future__ import annotations

import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.db import get_conn, init_db
from core.graph import neighbors
from core.ingestion import ingest_file
from core.projects import create_project

OUT_PATH = ROOT / "perf_results.md"


def _make_csv_bytes(n_rows: int) -> bytes:
    lines = ["transaction_id,source_account,target_account,transaction_amount,timestamp"]
    n_accts = max(50, n_rows // 20)
    for i in range(n_rows):
        s = f"ACC-{i % n_accts:05d}"
        t = f"ACC-{(i * 7 + 3) % n_accts:05d}"
        if s == t:
            t = f"ACC-{(i + 1) % n_accts:05d}"
        amt = 1000 + (i % 500) * 25
        lines.append(f"TXN-{i:06d},{s},{t},{amt}.00,2026-10-{(i % 28) + 1:02d}T10:00:00Z")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _bench_scale(n_rows: int) -> dict[str, str]:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / f"perf_{n_rows}.db"
        uploads_dir = Path(tmp) / "uploads"
        init_db(db_path)
        proj = create_project(f"Perf {n_rows}", db_path=db_path)
        pid = proj["project_id"]
        csv_bytes = _make_csv_bytes(n_rows)

        tracemalloc.start()

        t0 = time.perf_counter()
        ingest_file(pid, csv_bytes, f"tx_{n_rows}.csv", db_path=db_path, uploads_dir=uploads_dir)
        import_s = time.perf_counter() - t0

        t1 = time.perf_counter()
        with get_conn(db_path) as conn:
            rows = conn.execute(
                "SELECT source_record_id, row_ref FROM source_records WHERE project_id = ?",
                (pid,),
            ).fetchall()
        query_s = time.perf_counter() - t1

        n_accts = max(50, n_rows // 20)
        t2 = time.perf_counter()
        G = nx.MultiDiGraph()
        for i in range(n_rows):
            s = f"ACC-{i % n_accts:05d}"
            t = f"ACC-{(i * 7 + 3) % n_accts:05d}"
            if s == t:
                t = f"ACC-{(i + 1) % n_accts:05d}"
            G.add_edge(s, t, key=f"r{i}", relationship_type="transferred_to")
        build_s = time.perf_counter() - t2

        t3 = time.perf_counter()
        nb = neighbors(G, "ACC-00000", depth=3, direction="both")
        trav_s = time.perf_counter() - t3

        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

    return {
        "records": f"{n_rows:,}",
        "import_s": f"{import_s:.3f}s",
        "query_s": f"{query_s:.3f}s ({len(rows):,} rows)",
        "graph_build_s": f"{build_s:.3f}s",
        "bfs_depth3_s": f"{trav_s:.4f}s ({len(nb['nodes']):,} nodes)",
        "peak_mem_mb": f"{peak_bytes / (1024 * 1024):.1f} MB",
    }


def main() -> None:
    results = [_bench_scale(n) for n in (1_000, 10_000, 50_000)]
    lines = [
        "# Meow Meow — Performance Benchmark Results",
        "",
        "Measured on local Windows Python environment using synthetic transaction CSVs (SQLite WAL mode, NetworkX `MultiDiGraph`).",
        "",
        "| Records | Import Time | SQLite Query Time | Graph Build Time | BFS Traversal (depth 3) | Peak Memory |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r['records']} | {r['import_s']} | {r['query_s']} | {r['graph_build_s']} | {r['bfs_depth3_s']} | {r['peak_mem_mb']} |"
        )
    lines.append("")
    OUT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
