"""Minimal OpenRouter client (stdlib only).

Key: set OPENROUTER_API_KEY in the environment. Never commit it.
Cost controls: every call caps output tokens and reasoning, and the bout
runner stops if a bout's running cost passes --max-cost.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

API_URL = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouterError(RuntimeError):
    pass


def chat(model: str, messages: list[dict], *, max_tokens: int = 400,
         reasoning_max_tokens: int = 0, temperature: float = 0.9,
         timeout: float = 90, retries: int = 3) -> dict:
    """One chat completion. Returns {"text", "usage", "cost", "model"}."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise OpenRouterError(
            "OPENROUTER_API_KEY is not set. Use --sim for free simulated bouts.")
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
        "usage": {"include": True},  # ask OpenRouter to return cost
    }
    # Cap thinking. "exclude" keeps reasoning text out of the reply; we
    # rely on the structured private_notes field instead (see spec).
    if reasoning_max_tokens:
        body["reasoning"] = {"max_tokens": reasoning_max_tokens, "exclude": True}
    else:
        body["reasoning"] = {"effort": "low", "exclude": True}

    data = json.dumps(body).encode()
    req = urllib.request.Request(API_URL, data=data, headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "X-Title": "AI Fight League",
    })
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                resp = json.loads(r.read())
            if "error" in resp:
                raise OpenRouterError(str(resp["error"]))
            usage = resp.get("usage") or {}
            return {
                "text": resp["choices"][0]["message"].get("content") or "",
                "usage": usage,
                "cost": float(usage.get("cost") or 0.0),
                "model": resp.get("model", model),
            }
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read()[:300]!r}"
            if e.code in (400, 401, 402, 403):
                break  # not retryable (bad request, key, credits)
        except (urllib.error.URLError, TimeoutError, OpenRouterError) as e:
            last = str(e)
        time.sleep(2 ** attempt * 3)  # free models rate-limit hard
    raise OpenRouterError(f"{model}: {last}")
