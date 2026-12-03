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


_REASONING_REQUIRED: set[str] = set()


def _build_body(model: str, messages: list[dict], *, max_tokens: int,
                reasoning_max_tokens: int, temperature: float,
                force_reasoning: bool = False) -> dict:
    use_reasoning = force_reasoning or (model in _REASONING_REQUIRED)
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max(max_tokens, 6000) if use_reasoning else max_tokens,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
        "usage": {"include": True},  # ask OpenRouter to return cost
    }
    # We rely on the structured private_notes field instead of hidden thinking
    # tokens (which count against max_tokens and caused DeepSeek V4.1 Flash to
    # burn 3000+ invisible tokens per call). Models that mandate reasoning fall
    # back automatically to minimal effort with generous max_tokens headroom.
    if reasoning_max_tokens:
        body["reasoning"] = {"max_tokens": reasoning_max_tokens, "exclude": True}
    elif use_reasoning:
        body["reasoning"] = {"effort": "minimal", "exclude": True}
    else:
        body["reasoning"] = {"enabled": False}
    return body


def chat(model: str, messages: list[dict], *, max_tokens: int = 1200,
         reasoning_max_tokens: int = 0, temperature: float = 0.9,
         timeout: float = 90, retries: int = 3) -> dict:
    """One chat completion. Returns {"text", "usage", "cost", "model", "finish_reason"}."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise OpenRouterError(
            "OPENROUTER_API_KEY is not set. Use --sim for free simulated bouts.")

    force_reasoning = False
    last = None
    for attempt in range(retries):
        body = _build_body(
            model, messages, max_tokens=max_tokens,
            reasoning_max_tokens=reasoning_max_tokens,
            temperature=temperature, force_reasoning=force_reasoning,
        )
        data = json.dumps(body).encode()
        req = urllib.request.Request(API_URL, data=data, headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "X-Title": "AI Fight League",
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                resp = json.loads(r.read())
            if "error" in resp:
                raise OpenRouterError(str(resp["error"]))
            usage = resp.get("usage") or {}
            choice = resp["choices"][0]
            return {
                "text": choice["message"].get("content") or "",
                "usage": usage,
                "cost": float(usage.get("cost") or 0.0),
                "model": resp.get("model", model),
                "finish_reason": choice.get("finish_reason"),
            }
        except urllib.error.HTTPError as e:
            err_body = e.read()[:300]
            last = f"HTTP {e.code}: {err_body!r}"
            if (e.code == 400 and not force_reasoning and not reasoning_max_tokens
                    and b"reason" in err_body.lower()):
                _REASONING_REQUIRED.add(model)
                force_reasoning = True
                continue
            if e.code in (400, 401, 402, 403):
                break  # not retryable (bad request, key, credits)
        except (urllib.error.URLError, TimeoutError, OpenRouterError) as e:
            last = str(e)
        time.sleep(2 ** attempt * 3)  # free models rate-limit hard
    raise OpenRouterError(f"{model}: {last}")
