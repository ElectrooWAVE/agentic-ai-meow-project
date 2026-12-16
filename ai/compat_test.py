"""Provider/model tool-calling compatibility tests using dummy tools.

Only models that pass BOTH (b) single tool-call test and (c) multi-step tool-call test
are marked agent-compatible and selectable in the AI Investigator.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from ai.providers import ProviderError, chat_completion
from core.db import get_conn, new_id, utc_now

DUMMY_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_city_temp",
            "description": "Return the current temperature in Celsius for a city.",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string", "description": "City name"}},
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "celsius_to_fahrenheit",
            "description": "Convert a Celsius temperature value to Fahrenheit.",
            "parameters": {
                "type": "object",
                "properties": {"celsius": {"type": "number", "description": "Temperature in Celsius"}},
                "required": ["celsius"],
            },
        },
    },
]


def _execute_dummy_tool(name: str, args: dict[str, Any]) -> str:
    if name == "lookup_city_temp":
        return json.dumps({"city": args.get("city", "Pune"), "celsius": 25})
    if name == "celsius_to_fahrenheit":
        c = float(args.get("celsius", 25))
        return json.dumps({"celsius": c, "fahrenheit": round(c * 9 / 5 + 32, 1)})
    return json.dumps({"error": f"Unknown dummy tool: {name}"})


def _parse_tool_args(tool_call: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    fn = tool_call.get("function") or {}
    name = str(fn.get("name") or "")
    raw_args = fn.get("arguments") or "{}"
    if isinstance(raw_args, dict):
        return name, raw_args
    parsed = json.loads(raw_args)
    if not isinstance(parsed, dict):
        raise ValueError("Tool arguments must be a JSON object.")
    return name, parsed


def run_compatibility_test(
    provider: str,
    model: str,
    *,
    http_post: Callable[..., Any] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run (a) plain, (b) single tool-call, and (c) multi-step tool-call tests and persist."""
    kwargs: dict[str, Any] = {
        "provider": provider,
        "model": model,
        "allow_fallback": False,
        "max_retries": 1,
        "http_post": http_post,
        "db_path": db_path,
    }
    if sleep_fn is not None:
        kwargs["sleep_fn"] = sleep_fn

    details: dict[str, Any] = {}

    # (a) Plain response test
    plain_ok = False
    try:
        r_plain = chat_completion(
            [{"role": "user", "content": "Say hello in one short sentence."}],
            operation="compat_plain",
            **kwargs,
        )
        plain_ok = bool(str(r_plain.get("content") or "").strip())
        details["plain"] = "passed" if plain_ok else "empty response"
    except Exception as exc:
        details["plain"] = f"failed: {exc}"

    # (b) Single tool-call test
    single_tool_ok = False
    try:
        r_single = chat_completion(
            [{"role": "user", "content": "Use lookup_city_temp to check the temperature in Pune."}],
            tools=DUMMY_TOOLS,
            tool_choice="auto",
            operation="compat_single_tool",
            **kwargs,
        )
        calls = r_single.get("tool_calls") or []
        if calls:
            tname, targs = _parse_tool_args(calls[0])
            if tname == "lookup_city_temp" and "city" in targs:
                single_tool_ok = True
                details["single_tool"] = f"passed ({tname})"
            else:
                details["single_tool"] = f"unexpected tool call: {tname}"
        else:
            details["single_tool"] = "no tool_calls returned"
    except Exception as exc:
        details["single_tool"] = f"failed: {exc}"

    # (c) Multi-step tool-call test
    multi_tool_ok = False
    try:
        messages: list[dict[str, Any]] = [
            {
                "role": "user",
                "content": (
                    "First use lookup_city_temp for Pune, then call celsius_to_fahrenheit "
                    "on the returned temperature, then give the final answer."
                ),
            }
        ]
        saw_lookup = False
        saw_convert = False
        final_text = ""

        for _ in range(4):
            resp = chat_completion(
                messages,
                tools=DUMMY_TOOLS,
                tool_choice="auto",
                operation="compat_multi_tool",
                **kwargs,
            )
            calls = resp.get("tool_calls") or []
            if calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": resp.get("content") or "",
                        "tool_calls": calls,
                    }
                )
                for tc in calls:
                    tname, targs = _parse_tool_args(tc)
                    if tname == "lookup_city_temp":
                        saw_lookup = True
                    if tname == "celsius_to_fahrenheit":
                        saw_convert = True
                    result = _execute_dummy_tool(tname, targs)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.get("id") or "call_0",
                            "content": result,
                        }
                    )
            else:
                final_text = str(resp.get("content") or "").strip()
                break

        multi_tool_ok = bool(saw_lookup and saw_convert and final_text)
        details["multi_tool"] = (
            "passed"
            if multi_tool_ok
            else f"incomplete (lookup={saw_lookup}, convert={saw_convert}, final={bool(final_text)})"
        )
    except Exception as exc:
        details["multi_tool"] = f"failed: {exc}"

    agent_compatible = bool(single_tool_ok and multi_tool_ok)
    tested_at = utc_now()
    compat_id = new_id("cmp")

    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ai_model_compat (
                compat_id, provider, model, plain_ok, single_tool_ok,
                multi_tool_ok, agent_compatible, details_json, tested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                compat_id,
                provider,
                model,
                1 if plain_ok else 0,
                1 if single_tool_ok else 0,
                1 if multi_tool_ok else 0,
                1 if agent_compatible else 0,
                json.dumps(details),
                tested_at,
            ),
        )

    return {
        "compat_id": compat_id,
        "provider": provider,
        "model": model,
        "plain_ok": plain_ok,
        "single_tool_ok": single_tool_ok,
        "multi_tool_ok": multi_tool_ok,
        "agent_compatible": agent_compatible,
        "details": details,
        "tested_at": tested_at,
    }


def list_compat_results(*, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    """Return stored compatibility test results, newest first."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT compat_id, provider, model, plain_ok, single_tool_ok,
                   multi_tool_ok, agent_compatible, details_json, tested_at
            FROM ai_model_compat
            ORDER BY rowid DESC
            """
        ).fetchall()
    results: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["plain_ok"] = bool(item["plain_ok"])
        item["single_tool_ok"] = bool(item["single_tool_ok"])
        item["multi_tool_ok"] = bool(item["multi_tool_ok"])
        item["agent_compatible"] = bool(item["agent_compatible"])
        item["details"] = json.loads(item.get("details_json") or "{}")
        results.append(item)
    return results
