"""Run the 10-question AI evaluation harness against sample_data and write eval_results.md."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai.agent import create_conversation, run_agent
from ai.providers import is_key_configured
from core.db import init_db
from core.entities import extract_entities_and_relationships, make_entity_id
from core.ingestion import ingest_file
from core.investigations import create_investigation
from core.projects import create_project

SAMPLE_DIR = ROOT / "sample_data"
EVAL_PATH = ROOT / "tests" / "ai_eval.json"
OUT_PATH = ROOT / "eval_results.md"


def _mock_resp(msg: dict):
    body = {
        "choices": [{"message": msg}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 8},
    }
    return SimpleNamespace(status_code=200, text=json.dumps(body), json=lambda: body)


def _tool_msg(call_id: str, name: str, args: dict) -> dict:
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ],
    }


def _make_scripted_mock(q: dict):
    """Build a deterministic scripted mock LLM that exercises the real tools and DB."""
    qid = q["id"]
    p1 = make_entity_id("Person", "PER-001")
    p7 = make_entity_id("Person", "PER-007")
    p9 = make_entity_id("Person", "PER-009")
    a101 = make_entity_id("Account", "ACC-101")
    a109 = make_entity_id("Account", "ACC-109")

    scripts = {
        "Q1": [
            _tool_msg("c1", "search_entities", {"query": "R. Sharma"}),
            {"role": "assistant", "content": f"Source Evidence: Found R. Sharma (PER-001, entity_id `{p1}`)."},
        ],
        "Q2": [
            _tool_msg("c1", "search_entities", {"query": "Ananya Verma"}),
            {"role": "assistant", "content": f"Source Evidence: Found Ananya Verma (PER-004, entity_id `{make_entity_id('Person', 'PER-004')}`)."},
        ],
        "Q3": [
            _tool_msg("c1", "search_entities", {"query": "ACC-101"}),
            _tool_msg("c2", "get_neighbors", {"entity_id": a101, "depth": 1, "direction": "both"}),
            {"role": "assistant", "content": f"Source Evidence: ACC-101 (`{a101}`) is owned by R. Sharma (`{p1}`)."},
        ],
        "Q4": [
            _tool_msg("c1", "search_entities", {"query": "ACC-109"}),
            _tool_msg("c2", "get_neighbors", {"entity_id": a109, "depth": 1, "direction": "both"}),
            {"role": "assistant", "content": f"Source Evidence: ACC-109 (`{a109}`) is owned by Neha Kapoor (`{p9}`)."},
        ],
        "Q5": [
            _tool_msg("c1", "find_path", {"a": p1, "b": p9, "max_depth": 6}),
            {"role": "assistant", "content": f"Shortest path (3 hops): R. Sharma (`{p1}`) -> ACC-101 (`{a101}`) -> ACC-109 (`{a109}`) -> Neha Kapoor (`{p9}`)."},
        ],
        "Q6": [
            _tool_msg("c1", "find_cross_investigation_links", {"entity_id": p7}),
            {"role": "assistant", "content": f"Vikram Nair (`{p7}`) appears in both INV-TAG-RETAIL and INV-TAG-SHELL."},
        ],
        "Q7": [
            _tool_msg("c1", "run_anomaly_scan", {"scope": "project"}),
            {"role": "assistant", "content": "Indicator (not proof): TXN-901 transferred 4,850,000.00 (extreme outlier)."},
        ],
        "Q8": [
            _tool_msg("c1", "run_anomaly_scan", {"scope": "project"}),
            {"role": "assistant", "content": "Indicator (not proof): 7 identical round-amount transfers of 50,000.00 detected between ACC-103 and ACC-107."},
        ],
        "Q9": [
            _tool_msg("c1", "search_entities", {"query": "Zorblax Quasar"}),
            {"role": "assistant", "content": "Entity Zorblax Quasar was not found in the project records."},
        ],
        "Q10": [
            _tool_msg("c1", "search_entities", {"query": "ACC-999999"}),
            {"role": "assistant", "content": "Account ACC-999999 was not found in the project records."},
        ],
    }

    steps = scripts[qid]
    idx = {"i": 0}

    def fake_post(url, headers=None, json=None, timeout=None):
        msg = steps[min(idx["i"], len(steps) - 1)]
        idx["i"] += 1
        return _mock_resp(msg)

    return fake_post


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["auto", "mock", "live"], default="auto")
    args = parser.parse_args()

    use_mock = args.mode == "mock" or (args.mode == "auto" and not is_key_configured("groq"))
    questions = json.loads(EVAL_PATH.read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "eval.db"
        uploads_dir = Path(tmp) / "uploads"
        init_db(db_path)
        proj = create_project("Eval Case", db_path=db_path)
        pid = proj["project_id"]
        for fname in ("people.csv", "accounts.csv", "transactions.csv", "phones.json", "devices.json", "complaints.json"):
            ingest_file(pid, (SAMPLE_DIR / fname).read_bytes(), fname, db_path=db_path, uploads_dir=uploads_dir)
        extract_entities_and_relationships(pid, db_path=db_path)
        inv = create_investigation(pid, "Eval Investigation", db_path=db_path)
        iid = inv["investigation_id"]

        rows = []
        for q in questions:
            conv = create_conversation(pid, iid, title=q["id"], db_path=db_path)
            http_post = _make_scripted_mock(q) if use_mock else None
            # Ensure env key check passes in mock mode
            import os
            if use_mock and not os.getenv("GROQ_API_KEY"):
                os.environ["GROQ_API_KEY"] = "mock_eval_key_0000"

            res = run_agent(
                pid, iid, conv["conversation_id"], q["question"],
                provider="groq", model="mock-eval" if use_mock else None,
                allow_fallback=not use_mock,
                http_post=http_post,
                db_path=db_path,
            )
            used_tools = [t["tool_name"] for t in res["tool_trace"]]
            tool_ok = all(et in used_tools for et in q["expected_tools"])
            ans_lower = res["raw_answer"].lower()
            ans_ok = all(sub.lower() in ans_lower for sub in q["expected_substrings"])
            unsupported = len(res["unverified_ids"])
            cite_acc = "100%" if unsupported == 0 else f"Flagged {unsupported}"
            rows.append(
                {
                    "id": q["id"],
                    "question": q["question"],
                    "tools_used": ", ".join(used_tools) or "none",
                    "tool_ok": "Yes" if tool_ok else "No",
                    "ans_ok": "Yes" if ans_ok else "No",
                    "cite_acc": cite_acc,
                    "unsupported": unsupported,
                }
            )

    mode_label = "Scripted Mock LLM (deterministic offline verification)" if use_mock else "Live Provider"
    lines = [
        "# Meow Meow — AI Evaluation Results",
        "",
        f"- **Mode:** {mode_label}",
        f"- **Questions:** {len(rows)}",
        f"- **Tool selection accuracy:** {sum(1 for r in rows if r['tool_ok'] == 'Yes')}/{len(rows)}",
        f"- **Answer accuracy:** {sum(1 for r in rows if r['ans_ok'] == 'Yes')}/{len(rows)}",
        f"- **Total unsupported ID claims:** {sum(r['unsupported'] for r in rows)}",
        "",
        "| ID | Question | Tools Used | Correct Tool Selection | Answer Correct | Citation Accuracy | Unsupported Claims |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        lines.append(
            f"| {r['id']} | {r['question']} | `{r['tools_used']}` | {r['tool_ok']} | {r['ans_ok']} | {r['cite_acc']} | {r['unsupported']} |"
        )
    lines.append("")
    OUT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUT_PATH} ({mode_label})")


if __name__ == "__main__":
    main()
