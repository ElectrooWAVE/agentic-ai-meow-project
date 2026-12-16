"""Tests for ai/tools.py and ai/agent.py using a scripted mock LLM (no real keys)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ai.agent import (
    MAX_AGENT_STEPS,
    create_conversation,
    get_conversation_messages,
    list_conversations,
    run_agent,
)
from ai.tools import TOOL_NAMES, TOOL_SCHEMAS
from core.audit import list_events
from core.db import get_conn, init_db
from core.entities import extract_entities_and_relationships, make_entity_id
from core.ingestion import ingest_file
from core.investigations import create_investigation
from core.projects import create_project

SAMPLE_DIR = Path("sample_data")


def _mock_http_response(message: dict):
    body = {
        "choices": [{"message": message}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }
    return SimpleNamespace(status_code=200, text=json.dumps(body), json=lambda: body)


def _tool_call_msg(call_id: str, name: str, args: dict | str) -> dict:
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": args if isinstance(args, str) else json.dumps(args),
                },
            }
        ],
    }


@pytest.fixture()
def agent_env(tmp_path, monkeypatch):
    """Isolated project with sample data, 2 investigations, and fake Groq key."""
    db_path = tmp_path / "agent_test.db"
    uploads_dir = tmp_path / "uploads"
    init_db(db_path)
    monkeypatch.setenv("GROQ_API_KEY", "test_groq_agent_key_999")

    proj = create_project("Agent Case", db_path=db_path)
    pid = proj["project_id"]
    for fname in ("people.csv", "accounts.csv", "transactions.csv", "phones.json", "devices.json", "complaints.json"):
        ingest_file(pid, (SAMPLE_DIR / fname).read_bytes(), fname, db_path=db_path, uploads_dir=uploads_dir)
    extract_entities_and_relationships(pid, db_path=db_path)

    inv_a = create_investigation(pid, "Retail Fraud", db_path=db_path)
    inv_b = create_investigation(pid, "Shell Transfers", db_path=db_path)
    return {
        "db_path": db_path,
        "project_id": pid,
        "inv_a": inv_a["investigation_id"],
        "inv_b": inv_b["investigation_id"],
    }


def test_no_merge_or_unmerge_tools_exist():
    """Agent must never expose merge or unmerge tools."""
    lower_names = {n.lower() for n in TOOL_NAMES}
    assert all("merge" not in n for n in lower_names)
    assert len(TOOL_SCHEMAS) == 10


def test_multistep_tool_sequence_completes_and_saves_ai_hypothesis(agent_env):
    """Scripted multi-step sequence executes search -> neighbors -> save_finding -> final answer."""
    pid = agent_env["project_id"]
    inv_a = agent_env["inv_a"]
    db_path = agent_env["db_path"]
    per001 = make_entity_id("Person", "PER-001")

    conv = create_conversation(pid, inv_a, title="Lead 1", db_path=db_path)
    step = {"i": 0}
    script = [
        _tool_call_msg("c1", "search_entities", {"query": "R. Sharma"}),
        _tool_call_msg("c2", "get_neighbors", {"entity_id": per001, "depth": 1, "direction": "both"}),
        _tool_call_msg(
            "c3",
            "save_finding",
            {
                "title": "Possible link to ACC-101",
                "explanation": "R. Sharma owns ACC-101 per imported source evidence.",
                "entity_ids": [per001],
                "relationship_ids": [],
                "record_ids": [],
                "uncertainty": "Identity resolution not yet verified by analyst.",
            },
        ),
        {"role": "assistant", "content": f"Source Evidence shows R. Sharma ({per001}) connected to ACC-101."},
    ]

    def fake_post(url, headers=None, json=None, timeout=None):
        msg = script[step["i"]]
        step["i"] += 1
        return _mock_http_response(msg)

    res = run_agent(
        pid, inv_a, conv["conversation_id"], "Investigate R. Sharma",
        provider="groq", model="mock-model", http_post=fake_post, db_path=db_path,
    )

    assert res["stopped_by_cap"] is False
    assert res["steps_taken"] == 4
    assert [t["tool_name"] for t in res["tool_trace"]] == [
        "search_entities",
        "get_neighbors",
        "save_finding",
    ]
    assert res["unverified_ids"] == []

    # Verify finding was strictly saved as ai_hypothesis (never verified_finding).
    with get_conn(db_path) as conn:
        f_row = conn.execute("SELECT information_class FROM findings WHERE project_id = ?", (pid,)).fetchone()
    assert f_row["information_class"] == "ai_hypothesis"

    # Audit event logged.
    evts = list_events(project_id=pid, event_type="ai_agent_run", db_path=db_path)
    assert len(evts) == 1


def test_step_cap_stops_at_eight(agent_env):
    """If the model never stops issuing tool calls, the loop halts strictly at 8 steps."""
    pid = agent_env["project_id"]
    inv_a = agent_env["inv_a"]
    db_path = agent_env["db_path"]
    conv = create_conversation(pid, inv_a, title="Loop Test", db_path=db_path)

    def infinite_tool_post(url, headers=None, json=None, timeout=None):
        return _mock_http_response(_tool_call_msg("loop", "search_entities", {"query": "Sharma"}))

    res = run_agent(
        pid, inv_a, conv["conversation_id"], "Loop forever",
        provider="groq", model="mock-model", max_steps=20,  # even higher request is clamped to 8!
        http_post=infinite_tool_post, db_path=db_path,
    )
    assert res["steps_taken"] == MAX_AGENT_STEPS == 8
    assert res["stopped_by_cap"] is True
    assert len(res["tool_trace"]) == 8


def test_bad_tool_args_handled_gracefully_and_fed_back(agent_env):
    """Missing/invalid tool args return structured error payloads fed back to the model."""
    pid = agent_env["project_id"]
    inv_a = agent_env["inv_a"]
    db_path = agent_env["db_path"]
    conv = create_conversation(pid, inv_a, title="Bad Args", db_path=db_path)

    calls = {"i": 0}
    seen_tool_messages = []

    def fake_post(url, headers=None, json=None, timeout=None):
        for m in json.get("messages", []):
            if m.get("role") == "tool":
                seen_tool_messages.append(m["content"])
        calls["i"] += 1
        if calls["i"] == 1:
            return _mock_http_response(_tool_call_msg("b1", "get_entity", {}))  # missing entity_id
        if calls["i"] == 2:
            return _mock_http_response(_tool_call_msg("b2", "merge_entities", {"a": "1", "b": "2"}))  # disallowed tool!
        return _mock_http_response({"role": "assistant", "content": "Recovered after tool errors."})

    res = run_agent(
        pid, inv_a, conv["conversation_id"], "Test bad args",
        provider="groq", model="mock-model", http_post=fake_post, db_path=db_path,
    )
    assert res["tool_trace"][0]["ok"] is False
    assert "Missing required" in res["tool_trace"][0]["result"]["error"]
    assert res["tool_trace"][1]["ok"] is False
    assert "disallowed tool" in res["tool_trace"][1]["result"]["error"]
    assert len(seen_tool_messages) >= 2


def test_unknown_ids_flagged_as_unverified(agent_env):
    """Hallucinated IDs not present in any tool result are flagged as unverified."""
    pid = agent_env["project_id"]
    inv_a = agent_env["inv_a"]
    db_path = agent_env["db_path"]
    conv = create_conversation(pid, inv_a, title="Hallucination Check", db_path=db_path)

    fake_id = "srcrec_deadbeef1234"

    def fake_post(url, headers=None, json=None, timeout=None):
        return _mock_http_response(
            {"role": "assistant", "content": f"According to record {fake_id}, money was moved."}
        )

    res = run_agent(
        pid, inv_a, conv["conversation_id"], "Check records",
        provider="groq", model="mock-model", http_post=fake_post, db_path=db_path,
    )
    assert fake_id in res["unverified_ids"]
    assert "Unverified ID Warning" in res["answer"]


def test_conversations_saved_and_filterable_by_investigation(agent_env):
    """Conversations persist with timestamps and filter by investigation or project-wide."""
    pid = agent_env["project_id"]
    inv_a = agent_env["inv_a"]
    inv_b = agent_env["inv_b"]
    db_path = agent_env["db_path"]

    c1 = create_conversation(pid, inv_a, title="Retail Chat", db_path=db_path)
    c2 = create_conversation(pid, inv_b, title="Shell Chat", db_path=db_path)

    def fake_post(url, headers=None, json=None, timeout=None):
        return _mock_http_response({"role": "assistant", "content": "Noted."})

    run_agent(pid, inv_a, c1["conversation_id"], "Hello A", provider="groq", model="m", http_post=fake_post, db_path=db_path)
    run_agent(pid, inv_b, c2["conversation_id"], "Hello B", provider="groq", model="m", http_post=fake_post, db_path=db_path)

    convs_a = list_conversations(pid, investigation_id=inv_a, db_path=db_path)
    convs_b = list_conversations(pid, investigation_id=inv_b, db_path=db_path)
    convs_all = list_conversations(pid, investigation_id=None, db_path=db_path)

    assert [c["conversation_id"] for c in convs_a] == [c1["conversation_id"]]
    assert [c["conversation_id"] for c in convs_b] == [c2["conversation_id"]]
    assert len(convs_all) == 2

    msgs_a = get_conversation_messages(c1["conversation_id"], db_path=db_path)
    assert len(msgs_a) == 2
    assert msgs_a[0]["role"] == "user" and msgs_a[0]["content"] == "Hello A"
    assert msgs_a[1]["role"] == "assistant" and msgs_a[1]["information_class"] == "ai_hypothesis"
