"""Claude (Anthropic Messages API), one non-streaming call. Agents run these in parallel."""
from __future__ import annotations

import os

import httpx

API_URL = os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages"
_client: httpx.AsyncClient | None = None
_think: dict[str, dict | None] = {}  # model -> working `thinking` setting (None = omit)


class LLMError(Exception):
    pass


def api_key() -> str:
    return os.getenv("ANTHROPIC_API_KEY", "").strip()


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10), limits=httpx.Limits(max_connections=20))
    return _client


async def complete(model: str, system: str, user: str, max_tokens: int = 400) -> str:
    headers = {"x-api-key": api_key(), "anthropic-version": "2023-06-01", "content-type": "application/json"}
    options = [_think[model]] if model in _think else [{"type": "disabled"}, {"type": "between_tools"}, None]
    last = ""
    for opt in options:
        body = {"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": user}]}
        if opt:
            body["thinking"] = opt
        r = await client().post(API_URL, headers=headers, json=body)
        if r.status_code == 200:
            _think[model] = opt
            return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text").strip()
        last = f"{r.status_code}: {r.text[:200]}"
        if r.status_code in (401, 403):
            raise LLMError("API key rejected")
        if r.status_code == 429:
            raise LLMError("Claude is rate limited or out of credit")
        if r.status_code != 400:
            break
    raise LLMError(last or "Claude error")
