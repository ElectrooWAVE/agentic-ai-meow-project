"""Investigative AI agent orchestration with bounded tool execution and provenance."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from ai.providers import ProviderError, chat_completion
from ai.tools import TOOL_SCHEMAS, execute_tool, extract_ids_from_text, extract_known_ids
from core.audit import log_event
from core.db import get_conn, new_id, utc_now

MAX_AGENT_STEPS = 8

SYSTEM_PROMPT = """You are the Meow Meow AI Investigator. Follow these strict rules:
1. Never invent source records, entities, or relationships. Use only facts returned by tools.
2. Always cite exact entity IDs, relationship IDs, and source record IDs from tool outputs.
3. Clearly separate Source Evidence from AI Hypothesis.
4. Explicitly state uncertainty and any missing information.
5. Mark analyst notes as unverified assumptions, never as source evidence.
6. Treat anomalies as analytical indicators, not proof of fraud or criminal activity.
7. Search project-wide when investigating and label which investigation each hit belongs to.
8. Clearly distinguish records belonging to the selected investigation from other investigations.
9. Never attempt to merge or unmerge entities; only analysts may perform merges.
"""


def create_conversation(
    project_id: str,
    investigation_id: str,
    title: str = "New Investigation Chat",
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Create a new AI conversation scoped to an investigation."""
    cid = new_id("conv")
    now = utc_now()
    final_title = (title or "").strip() or "New Investigation Chat"
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ai_conversations (
                conversation_id, project_id, investigation_id, title, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (cid, project_id, investigation_id, final_title, now, now),
        )
    return {
        "conversation_id": cid,
        "project_id": project_id,
        "investigation_id": investigation_id,
        "title": final_title,
        "created_at": now,
        "updated_at": now,
    }


def list_conversations(
    project_id: str,
    *,
    investigation_id: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """List conversations for an investigation, or all project conversations if None."""
    with get_conn(db_path) as conn:
        if investigation_id:
            rows = conn.execute(
                """
                SELECT c.*, i.name AS investigation_name
                FROM ai_conversations c
                JOIN investigations i ON i.investigation_id = c.investigation_id
                WHERE c.project_id = ? AND c.investigation_id = ?
                ORDER BY c.updated_at DESC, c.rowid DESC
                """,
                (project_id, investigation_id),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT c.*, i.name AS investigation_name
                FROM ai_conversations c
                JOIN investigations i ON i.investigation_id = c.investigation_id
                WHERE c.project_id = ?
                ORDER BY c.updated_at DESC, c.rowid DESC
                """,
                (project_id,),
            ).fetchall()
    return [dict(r) for r in rows]


def get_conversation_messages(
    conversation_id: str,
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return all messages for a conversation in chronological order."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT message_id, conversation_id, role, content, tool_calls_json,
                   provider, model, information_class, created_at
            FROM ai_messages
            WHERE conversation_id = ?
            ORDER BY rowid ASC
            """,
            (conversation_id,),
        ).fetchall()
    results: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["tool_trace"] = json.loads(item.get("tool_calls_json") or "[]")
        results.append(item)
    return results


def _append_message(
    conversation_id: str,
    role: str,
    content: str,
    *,
    tool_trace: list[dict[str, Any]] | None = None,
    provider: str = "",
    model: str = "",
    information_class: str = "ai_hypothesis",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    mid = new_id("msg")
    now = utc_now()
    trace_json = json.dumps(tool_trace or [], ensure_ascii=False, default=str)
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ai_messages (
                message_id, conversation_id, role, content, tool_calls_json,
                provider, model, information_class, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (mid, conversation_id, role, content, trace_json, provider, model, information_class, now),
        )
        conn.execute(
            "UPDATE ai_conversations SET updated_at = ? WHERE conversation_id = ?",
            (now, conversation_id),
        )
    return {
        "message_id": mid,
        "conversation_id": conversation_id,
        "role": role,
        "content": content,
        "tool_trace": tool_trace or [],
        "provider": provider,
        "model": model,
        "information_class": information_class,
        "created_at": now,
    }


def run_agent(
    project_id: str,
    investigation_id: str,
    conversation_id: str,
    user_message: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    max_steps: int = MAX_AGENT_STEPS,
    allow_fallback: bool = True,
    analyst_label: str = "analyst",
    http_post: Callable[..., Any] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run the bounded tool-calling investigative agent loop (hard cap: 8 steps)."""
    step_cap = min(max(1, int(max_steps)), MAX_AGENT_STEPS)

    # Persist user message first
    _append_message(
        conversation_id,
        "user",
        user_message,
        information_class="analyst_note",
        db_path=db_path,
    )

    history = get_conversation_messages(conversation_id, db_path=db_path)
    llm_messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": f"{SYSTEM_PROMPT}\nSelected investigation_id: {investigation_id}",
        }
    ]
    for m in history:
        if m["role"] in ("user", "assistant"):
            llm_messages.append({"role": m["role"], "content": m["content"]})

    known_ids: set[str] = {project_id, investigation_id, conversation_id}
    tool_trace: list[dict[str, Any]] = []
    final_answer = ""
    used_provider = provider or ""
    used_model = model or ""
    stopped_by_cap = False
    steps_taken = 0

    call_kwargs: dict[str, Any] = {
        "tools": TOOL_SCHEMAS,
        "tool_choice": "auto",
        "provider": provider,
        "model": model,
        "allow_fallback": allow_fallback,
        "operation": "agent_step",
        "http_post": http_post,
        "db_path": db_path,
    }
    if sleep_fn is not None:
        call_kwargs["sleep_fn"] = sleep_fn

    for step_idx in range(1, step_cap + 1):
        steps_taken = step_idx
        resp = chat_completion(llm_messages, **call_kwargs)
        used_provider = resp.get("provider") or used_provider
        used_model = resp.get("model") or used_model
        calls = resp.get("tool_calls") or []

        if not calls:
            final_answer = str(resp.get("content") or "").strip()
            break

        llm_messages.append(
            {
                "role": "assistant",
                "content": resp.get("content") or "",
                "tool_calls": calls,
            }
        )

        for tc in calls:
            fn = tc.get("function") or {}
            tool_name = str(fn.get("name") or "")
            raw_args = fn.get("arguments") or "{}"
            result = execute_tool(
                tool_name,
                raw_args,
                project_id=project_id,
                investigation_id=investigation_id,
                analyst_label="ai_agent",
                db_path=db_path,
            )
            known_ids.update(extract_known_ids(result))
            tool_trace.append(
                {
                    "step": step_idx,
                    "tool_name": tool_name,
                    "arguments": raw_args,
                    "result": result,
                    "ok": bool(result.get("ok", False)),
                }
            )
            llm_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id") or f"call_{step_idx}",
                    "content": json.dumps(result, ensure_ascii=False, default=str),
                }
            )
    else:
        stopped_by_cap = True
        if not final_answer:
            final_answer = (
                f"Agent stopped after reaching the maximum step cap ({step_cap} steps). "
                "Please narrow the question or inspect the tool trace for partial evidence."
            )

    cited_ids = extract_ids_from_text(final_answer)
    unverified_ids = sorted(cid for cid in cited_ids if cid not in known_ids)

    display_answer = final_answer
    if unverified_ids:
        display_answer += (
            "\n\n> **Unverified ID Warning:** The following ID(s) in this response "
            "did not appear in any tool result and should be treated as unverified: "
            + ", ".join(f"`{uid}`" for uid in unverified_ids)
        )

    saved = _append_message(
        conversation_id,
        "assistant",
        display_answer,
        tool_trace=tool_trace,
        provider=used_provider,
        model=used_model,
        information_class="ai_hypothesis",
        db_path=db_path,
    )

    log_event(
        project_id=project_id,
        investigation_id=investigation_id,
        event_type="ai_agent_run",
        entity_id=conversation_id,
        analyst_label=analyst_label,
        details={
            "provider": used_provider,
            "model": used_model,
            "steps_taken": steps_taken,
            "stopped_by_cap": stopped_by_cap,
            "tools_called": [t["tool_name"] for t in tool_trace],
            "unverified_ids": unverified_ids,
        },
        db_path=db_path,
    )

    return {
        "message_id": saved["message_id"],
        "conversation_id": conversation_id,
        "answer": display_answer,
        "raw_answer": final_answer,
        "tool_trace": tool_trace,
        "steps_taken": steps_taken,
        "step_cap": step_cap,
        "stopped_by_cap": stopped_by_cap,
        "unverified_ids": unverified_ids,
        "provider": used_provider,
        "model": used_model,
    }
