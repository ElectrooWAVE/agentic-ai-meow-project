"""OpenAI-compatible AI provider wrapper for Groq, Google Gemini, and OpenRouter.

API keys are loaded strictly from environment variables (.env) and are never stored
in the database, returned in settings dicts, or written to logs.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable

import requests
from dotenv import load_dotenv

from core.db import get_conn, new_id, utc_now

load_dotenv()

PROVIDER_DEFAULTS: dict[str, dict[str, Any]] = {
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "key_env": "GROQ_API_KEY",
        "model_env": "GROQ_MODEL",
        "default_model": "llama-3.3-70b-versatile",
        "models": [
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
            "mixtral-8x7b-32768",
        ],
        "priority": 1,
    },
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "key_env": "GEMINI_API_KEY",
        "model_env": "GEMINI_MODEL",
        "default_model": "gemini-2.5-flash",
        "models": [
            "gemini-2.5-flash",
            "gemini-2.0-flash",
        ],
        "priority": 2,
    },
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "key_env": "OPENROUTER_API_KEY",
        "model_env": "OPENROUTER_MODEL",
        "default_model": "meta-llama/llama-3.3-70b-instruct:free",
        "models": [
            "meta-llama/llama-3.3-70b-instruct:free",
            "openai/gpt-4o-mini",
        ],
        "priority": 3,
    },
}


class ProviderError(RuntimeError):
    """Raised when one or more AI providers fail to fulfill a request."""


def _scrub_secrets(text: str) -> str:
    """Remove any configured provider API key substrings from text before logging."""
    cleaned = str(text or "")
    for cfg in PROVIDER_DEFAULTS.values():
        key = os.getenv(cfg["key_env"], "").strip()
        if key and len(key) >= 8:
            cleaned = cleaned.replace(key, "[REDACTED]")
    return cleaned


def _get_api_key(provider: str) -> str:
    """Read provider API key from environment only (never from DB)."""
    if provider not in PROVIDER_DEFAULTS:
        raise ProviderError(f"Unknown provider: {provider}")
    return os.getenv(PROVIDER_DEFAULTS[provider]["key_env"], "").strip()


def is_key_configured(provider: str) -> bool:
    """Return True if the provider's API key env var is non-empty (without exposing it)."""
    return bool(_get_api_key(provider))


def ensure_default_provider_settings(*, db_path: str | Path | None = None) -> None:
    """Seed non-secret provider settings rows idempotently."""
    now = utc_now()
    preferred = os.getenv("AI_PROVIDER", "groq").strip().lower()
    if preferred not in PROVIDER_DEFAULTS:
        preferred = "groq"

    with get_conn(db_path) as conn:
        for name, cfg in PROVIDER_DEFAULTS.items():
            exists = conn.execute(
                "SELECT 1 FROM ai_provider_settings WHERE provider = ?",
                (name,),
            ).fetchone()
            if exists is None:
                default_model = os.getenv(cfg["model_env"], cfg["default_model"]).strip() or cfg["default_model"]
                models = list(dict.fromkeys([default_model, *cfg["models"]]))
                conn.execute(
                    """
                    INSERT INTO ai_provider_settings (
                        provider, base_url, default_model, models_json,
                        enabled, priority, is_active, updated_at
                    ) VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (
                        name,
                        cfg["base_url"],
                        default_model,
                        json.dumps(models),
                        cfg["priority"],
                        1 if name == preferred else 0,
                        now,
                    ),
                )


def list_provider_settings(*, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    """Return non-secret provider settings ordered by fallback priority."""
    ensure_default_provider_settings(db_path=db_path)
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT provider, base_url, default_model, models_json,
                   enabled, priority, is_active, updated_at
            FROM ai_provider_settings
            ORDER BY priority ASC, provider ASC
            """
        ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["models"] = json.loads(item.get("models_json") or "[]")
        item["enabled"] = bool(item["enabled"])
        item["is_active"] = bool(item["is_active"])
        item["key_configured"] = is_key_configured(item["provider"])
        result.append(item)
    return result


def update_provider_settings(
    provider: str,
    *,
    default_model: str | None = None,
    models: list[str] | None = None,
    enabled: bool | None = None,
    priority: int | None = None,
    is_active: bool | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Update non-secret provider configuration in SQLite."""
    ensure_default_provider_settings(db_path=db_path)
    if provider not in PROVIDER_DEFAULTS:
        raise ValueError(f"Unknown provider: {provider}")

    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM ai_provider_settings WHERE provider = ?",
            (provider,),
        ).fetchone()
        new_default = (default_model or row["default_model"]).strip()
        new_models = list(dict.fromkeys(m.strip() for m in (models if models is not None else json.loads(row["models_json"])) if m.strip()))
        if new_default and new_default not in new_models:
            new_models.insert(0, new_default)
        new_enabled = row["enabled"] if enabled is None else (1 if enabled else 0)
        new_priority = row["priority"] if priority is None else int(priority)

        if is_active:
            conn.execute("UPDATE ai_provider_settings SET is_active = 0")
            new_active = 1
        elif is_active is False:
            new_active = 0
        else:
            new_active = row["is_active"]

        conn.execute(
            """
            UPDATE ai_provider_settings
            SET default_model = ?, models_json = ?, enabled = ?,
                priority = ?, is_active = ?, updated_at = ?
            WHERE provider = ?
            """,
            (new_default, json.dumps(new_models), new_enabled, new_priority, new_active, utc_now(), provider),
        )
    return next(p for p in list_provider_settings(db_path=db_path) if p["provider"] == provider)


def set_active_provider(provider: str, *, db_path: str | Path | None = None) -> dict[str, Any]:
    """Manually switch the active AI provider."""
    return update_provider_settings(provider, is_active=True, enabled=True, db_path=db_path)


def _log_usage(
    *,
    provider: str,
    model: str,
    operation: str,
    status: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    latency_ms: int = 0,
    error_message: str = "",
    db_path: str | Path | None = None,
) -> None:
    """Persist token usage or scrubbed error metadata in ai_usage_logs."""
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ai_usage_logs (
                log_id, provider, model, operation, status,
                prompt_tokens, completion_tokens, latency_ms, error_message, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id("ailog"),
                provider,
                model,
                operation,
                status,
                int(prompt_tokens or 0),
                int(completion_tokens or 0),
                int(latency_ms or 0),
                _scrub_secrets(error_message)[:500],
                utc_now(),
            ),
        )


def list_usage_logs(
    *,
    limit: int = 200,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return recent AI usage and error logs (never containing API keys)."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT log_id, provider, model, operation, status,
                   prompt_tokens, completion_tokens, latency_ms, error_message, created_at
            FROM ai_usage_logs
            ORDER BY rowid DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def _provider_order(
    preferred: str | None,
    *,
    allow_fallback: bool,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    settings = list_provider_settings(db_path=db_path)
    by_name = {s["provider"]: s for s in settings}

    if preferred:
        if preferred not in by_name:
            raise ProviderError(f"Unknown provider: {preferred}")
        ordered = [by_name[preferred]]
        if allow_fallback:
            for s in settings:
                if s["provider"] != preferred and s["enabled"]:
                    ordered.append(s)
        return ordered

    active = [s for s in settings if s["is_active"] and s["enabled"]]
    others = [s for s in settings if not s["is_active"] and s["enabled"]]
    ordered = active + others
    if not ordered:
        raise ProviderError("No AI providers are enabled.")
    return ordered if allow_fallback else ordered[:1]


def _call_single_provider(
    cfg: dict[str, Any],
    model: str,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    temperature: float = 0.1,
    max_retries: int = 3,
    base_backoff: float = 0.5,
    timeout: float = 45.0,
    operation: str = "chat",
    http_post: Callable[..., Any] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Execute one OpenAI-compatible /chat/completions request with 429/5xx backoff."""
    provider = cfg["provider"]
    api_key = _get_api_key(provider)
    if not api_key:
        err = f"API key env var '{PROVIDER_DEFAULTS[provider]['key_env']}' is not configured."
        _log_usage(provider=provider, model=model, operation=operation, status="error", error_message=err, db_path=db_path)
        raise ProviderError(err)

    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice if tool_choice is not None else "auto"

    post = http_post or requests.post
    last_error = ""

    for attempt in range(max_retries + 1):
        t0 = time.monotonic()
        try:
            resp = post(url, headers=headers, json=payload, timeout=timeout)
            latency_ms = int((time.monotonic() - t0) * 1000)
        except Exception as exc:
            last_error = _scrub_secrets(str(exc))
            if attempt < max_retries:
                sleep_fn(base_backoff * (2 ** attempt))
                continue
            _log_usage(
                provider=provider, model=model, operation=operation,
                status="error", latency_ms=int((time.monotonic() - t0) * 1000),
                error_message=last_error, db_path=db_path,
            )
            raise ProviderError(f"{provider}/{model} request failed: {last_error}") from exc

        status_code = getattr(resp, "status_code", 200)
        if status_code == 429 or status_code >= 500:
            last_error = _scrub_secrets(f"HTTP {status_code}: {getattr(resp, 'text', '')[:200]}")
            if attempt < max_retries:
                sleep_fn(base_backoff * (2 ** attempt))
                continue
            _log_usage(
                provider=provider, model=model, operation=operation,
                status="rate_limited" if status_code == 429 else "error",
                latency_ms=latency_ms, error_message=last_error, db_path=db_path,
            )
            raise ProviderError(f"{provider}/{model} failed after retries: {last_error}")

        if status_code >= 400:
            last_error = _scrub_secrets(f"HTTP {status_code}: {getattr(resp, 'text', '')[:250]}")
            _log_usage(
                provider=provider, model=model, operation=operation,
                status="error", latency_ms=latency_ms, error_message=last_error, db_path=db_path,
            )
            raise ProviderError(f"{provider}/{model} error: {last_error}")

        data = resp.json()
        usage = data.get("usage") or {}
        _log_usage(
            provider=provider,
            model=model,
            operation=operation,
            status="ok",
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            latency_ms=latency_ms,
            db_path=db_path,
        )
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        return {
            "provider": provider,
            "model": model,
            "message": message,
            "content": message.get("content") or "",
            "tool_calls": message.get("tool_calls") or [],
            "usage": usage,
            "raw": data,
        }

    raise ProviderError(f"{provider}/{model} failed: {last_error}")


def chat_completion(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    provider: str | None = None,
    model: str | None = None,
    temperature: float = 0.1,
    allow_fallback: bool = True,
    max_retries: int = 3,
    base_backoff: float = 0.5,
    operation: str = "chat",
    http_post: Callable[..., Any] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Send a chat completion using the active/requested provider with optional fallback."""
    order = _provider_order(provider, allow_fallback=allow_fallback, db_path=db_path)
    errors: list[str] = []

    for idx, cfg in enumerate(order):
        chosen_model = model if (idx == 0 and model) else cfg["default_model"]
        try:
            return _call_single_provider(
                cfg,
                chosen_model,
                messages,
                tools=tools,
                tool_choice=tool_choice,
                temperature=temperature,
                max_retries=max_retries,
                base_backoff=base_backoff,
                operation=operation,
                http_post=http_post,
                sleep_fn=sleep_fn,
                db_path=db_path,
            )
        except ProviderError as exc:
            errors.append(_scrub_secrets(str(exc)))
            continue

    raise ProviderError("All AI providers failed: " + " | ".join(errors))


def test_connectivity(
    provider: str,
    model: str | None = None,
    *,
    http_post: Callable[..., Any] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Verify connectivity and basic text response for a provider/model."""
    try:
        res = chat_completion(
            [{"role": "user", "content": "Reply with OK."}],
            provider=provider,
            model=model,
            allow_fallback=False,
            max_retries=1,
            operation="connectivity_test",
            http_post=http_post,
            sleep_fn=sleep_fn,
            db_path=db_path,
        )
        return {"ok": True, "provider": res["provider"], "model": res["model"], "reply": res["content"][:120]}
    except ProviderError as exc:
        return {"ok": False, "provider": provider, "model": model or "", "error": _scrub_secrets(str(exc))}


def get_agent_compatible_models(*, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    """Return only provider/model pairs that passed BOTH single and multi-step tool tests."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT provider, model, plain_ok, single_tool_ok, multi_tool_ok,
                   agent_compatible, tested_at
            FROM ai_model_compat
            WHERE agent_compatible = 1
            ORDER BY tested_at DESC
            """
        ).fetchall()
    seen: set[tuple[str, str]] = set()
    compat: list[dict[str, Any]] = []
    for r in rows:
        key = (r["provider"], r["model"])
        if key not in seen:
            seen.add(key)
            compat.append(dict(r))
    return compat
