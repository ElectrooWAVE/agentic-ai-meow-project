"""Mocked-HTTP tests for ai/providers.py and ai/compat_test.py (no real keys needed)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from ai.compat_test import list_compat_results, run_compatibility_test
from ai.providers import (
    ProviderError,
    chat_completion,
    get_agent_compatible_models,
    list_provider_settings,
    list_usage_logs,
    set_active_provider,
    test_connectivity as check_connectivity,
    update_provider_settings,
)
from core.db import init_db


def _mock_response(status_code: int, body: dict | None = None, text: str = ""):
    return SimpleNamespace(
        status_code=status_code,
        text=text or (json.dumps(body) if body else ""),
        json=lambda: body or {},
    )


@pytest.fixture()
def ai_env(tmp_path, monkeypatch):
    """Isolated DB with fake env API keys (never real keys)."""
    db_path = tmp_path / "ai_test.db"
    init_db(db_path)
    monkeypatch.setenv("GROQ_API_KEY", "test_groq_secret_123456")
    monkeypatch.setenv("GEMINI_API_KEY", "test_gemini_secret_123456")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test_openrouter_secret_123456")
    return db_path


def test_provider_urls_headers_and_no_keys_in_db(ai_env):
    """Groq, Gemini, and OpenRouter use verified OpenAI-compatible URLs and never store keys in DB."""
    seen_urls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        seen_urls.append((url, headers["Authorization"]))
        return _mock_response(
            200,
            {
                "choices": [{"message": {"role": "assistant", "content": "OK"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2},
            },
        )

    for prov in ("groq", "gemini", "openrouter"):
        res = check_connectivity(prov, http_post=fake_post, db_path=ai_env)
        assert res["ok"] is True

    assert seen_urls[0][0] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen_urls[1][0] == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert seen_urls[2][0] == "https://openrouter.ai/api/v1/chat/completions"

    # Settings and DB must never contain raw secret keys.
    settings = list_provider_settings(db_path=ai_env)
    raw_settings_text = json.dumps(settings)
    assert "test_groq_secret_123456" not in raw_settings_text
    assert "test_gemini_secret_123456" not in raw_settings_text
    assert "test_openrouter_secret_123456" not in raw_settings_text

    logs = list_usage_logs(db_path=ai_env)
    assert len(logs) == 3
    assert all(l["status"] == "ok" and l["prompt_tokens"] == 5 for l in logs)


def test_retry_with_backoff_on_429_rate_limit(ai_env):
    """HTTP 429 triggers exponential backoff retries and succeeds when provider recovers."""
    attempts = {"count": 0}
    sleeps: list[float] = []

    def fake_post(url, headers=None, json=None, timeout=None):
        attempts["count"] += 1
        if attempts["count"] < 3:
            return _mock_response(429, text="Rate limit exceeded test_groq_secret_123456")
        return _mock_response(
            200,
            {
                "choices": [{"message": {"role": "assistant", "content": "recovered"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 1},
            },
        )

    res = chat_completion(
        [{"role": "user", "content": "ping"}],
        provider="groq",
        allow_fallback=False,
        max_retries=3,
        base_backoff=0.25,
        http_post=fake_post,
        sleep_fn=sleeps.append,
        db_path=ai_env,
    )
    assert res["content"] == "recovered"
    assert attempts["count"] == 3
    assert sleeps == [0.25, 0.5]


def test_manual_switch_and_fallback_order_plus_secret_scrubbing(ai_env):
    """When active provider fails, fallback calls next provider by priority and scrubs secrets."""
    update_provider_settings("groq", priority=1, db_path=ai_env)
    update_provider_settings("openrouter", priority=2, db_path=ai_env)
    update_provider_settings("gemini", priority=3, db_path=ai_env)
    set_active_provider("groq", db_path=ai_env)

    called_urls: list[str] = []

    def fake_post(url, headers=None, json=None, timeout=None):
        called_urls.append(url)
        if "groq.com" in url:
            return _mock_response(401, text="Invalid key test_groq_secret_123456")
        return _mock_response(
            200,
            {
                "choices": [{"message": {"role": "assistant", "content": "from openrouter"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 3},
            },
        )

    res = chat_completion(
        [{"role": "user", "content": "hello"}],
        allow_fallback=True,
        http_post=fake_post,
        sleep_fn=lambda _: None,
        db_path=ai_env,
    )
    assert res["provider"] == "openrouter"
    assert res["content"] == "from openrouter"
    assert "groq.com" in called_urls[0]
    assert "openrouter.ai" in called_urls[1]

    logs = list_usage_logs(db_path=ai_env)
    error_log = next(l for l in logs if l["status"] == "error")
    assert "test_groq_secret_123456" not in error_log["error_message"]
    assert "[REDACTED]" in error_log["error_message"]


def test_compat_test_marks_agent_compatible_only_when_b_and_c_pass(ai_env):
    """Only models passing BOTH single tool-call (b) and multi-step tool-call (c) are agent-compatible."""
    # Case 1: Model passes plain (a) only, returns no tool calls -> NOT agent-compatible.
    def plain_only_post(url, headers=None, json=None, timeout=None):
        return _mock_response(200, {"choices": [{"message": {"role": "assistant", "content": "Hello!"}}]})

    r1 = run_compatibility_test(
        "groq", "plain-only-model", http_post=plain_only_post, sleep_fn=lambda _: None, db_path=ai_env
    )
    assert r1["plain_ok"] is True
    assert r1["single_tool_ok"] is False
    assert r1["multi_tool_ok"] is False
    assert r1["agent_compatible"] is False

    # Case 2: Model passes (a), (b), and (c) -> agent-compatible!
    multi_step_counter = {"n": 0}

    def full_agent_post(url, headers=None, json=None, timeout=None):
        msgs = json.get("messages", [])
        tools = json.get("tools")
        if not tools:
            return _mock_response(200, {"choices": [{"message": {"role": "assistant", "content": "Hello!"}}]})
        # Single tool test
        if len(msgs) == 1 and "check the temperature" in msgs[0]["content"]:
            return _mock_response(
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_s1",
                                        "type": "function",
                                        "function": {"name": "lookup_city_temp", "arguments": '{"city": "Pune"}'},
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        # Multi-step tool test
        multi_step_counter["n"] += 1
        if multi_step_counter["n"] == 1:
            return _mock_response(
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_m1",
                                        "type": "function",
                                        "function": {"name": "lookup_city_temp", "arguments": '{"city": "Pune"}'},
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        if multi_step_counter["n"] == 2:
            return _mock_response(
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_m2",
                                        "type": "function",
                                        "function": {"name": "celsius_to_fahrenheit", "arguments": '{"celsius": 25}'},
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        return _mock_response(
            200,
            {"choices": [{"message": {"role": "assistant", "content": "Pune is 25°C (77°F)."}}]},
        )

    r2 = run_compatibility_test(
        "groq", "agent-model-ok", http_post=full_agent_post, sleep_fn=lambda _: None, db_path=ai_env
    )
    assert r2["plain_ok"] is True
    assert r2["single_tool_ok"] is True
    assert r2["multi_tool_ok"] is True
    assert r2["agent_compatible"] is True

    compat = get_agent_compatible_models(db_path=ai_env)
    assert [(c["provider"], c["model"]) for c in compat] == [("groq", "agent-model-ok")]
    assert len(list_compat_results(db_path=ai_env)) == 2
