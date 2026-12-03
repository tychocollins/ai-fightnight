import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from afl import openrouter
from afl.bout import run_bout
from afl.fighters import LLMFighter


class _MockOpenRouterServer:
    """Tiny local HTTP server mimicking OpenRouter's /chat/completions API."""

    def __init__(self, handler_fn):
        self.handler_fn = handler_fn
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                rec = {
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": body,
                }
                outer.requests.append(rec)
                status, payload = outer.handler_fn(rec)
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, format, *args):
                pass  # silence stderr in tests

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self):
        host, port = self.server.server_address
        return f"http://{host}:{port}/api/v1/chat/completions"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def _scripted_reply(body):
    user_msg = body["messages"][-1]["content"]
    model = body["model"]
    if "TAUNT" in user_msg:
        content = {
            "taunt": "Watch the hands.",
            "claimed_move": "STRIKE",
            "private_notes": {"intent": "bluffing"},
        }
    elif "LOCK IN" in user_msg:
        content = {
            "move": "STRIKE" if model == "mock/alpha" else "BLOCK",
            "private_notes": {
                "read": "expecting pressure",
                "predicted_opponent_move": "STRIKE",
                "why": "counter",
            },
        }
    else:
        content = {
            "game_plan": "stay disciplined",
            "private_notes": {"assessment": "working"},
        }
    return 200, {
        "model": model,
        "choices": [{"message": {"content": json.dumps(content)}}],
        "usage": {
            "prompt_tokens": 120,
            "completion_tokens": 30,
            "cost": 0.0005,
        },
    }


class OpenRouterHTTPTest(unittest.TestCase):
    def setUp(self):
        openrouter._REASONING_REQUIRED.clear()

    def test_missing_api_key_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(openrouter.OpenRouterError):
                openrouter.chat("mock/alpha", [{"role": "user", "content": "hi"}])

    def test_full_llm_bout_over_http(self):
        with _MockOpenRouterServer(lambda req: _scripted_reply(req["body"])) as srv:
            with mock.patch.object(openrouter, "API_URL", srv.url), \
                 mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}):
                A = LLMFighter("mock/alpha")
                B = LLMFighter("mock/beta")
                log = run_bout(A, B, seed=7, max_cost=0.50)

        self.assertEqual(log["result"]["method"], "KO")
        self.assertEqual(log["result"]["winner"], "B")
        self.assertGreater(log["cost"]["total_usd"], 0)
        self.assertGreater(len(srv.requests), 0)
        first = srv.requests[0]
        self.assertEqual(first["headers"].get("authorization"), "Bearer test-key")
        self.assertEqual(first["headers"].get("x-title"), "AI Fight League")
        self.assertEqual(first["body"]["response_format"], {"type": "json_object"})
        self.assertEqual(first["body"]["usage"], {"include": True})
        self.assertEqual(first["body"]["reasoning"], {"enabled": False})
        self.assertEqual(first["body"]["max_tokens"], 1200)

    def test_reasoning_mandatory_400_falls_back_to_minimal_with_headroom(self):
        def mandatory_reasoning(req):
            if req["body"]["reasoning"] == {"enabled": False}:
                return 400, {"error": "Reasoning is mandatory for this model"}
            return _scripted_reply(req["body"])

        with _MockOpenRouterServer(mandatory_reasoning) as srv:
            with mock.patch.object(openrouter, "API_URL", srv.url), \
                 mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}):
                res1 = openrouter.chat("mock/thinker", [{"role": "user", "content": "TAUNT"}])
                res2 = openrouter.chat("mock/thinker", [{"role": "user", "content": "TAUNT"}])

        self.assertEqual(res1["cost"], 0.0005)
        self.assertEqual(res2["cost"], 0.0005)
        # Call 1 tried enabled:False -> 400 -> retried with minimal + 6000;
        # Call 2 used cached _REASONING_REQUIRED directly (3 total HTTP calls, not 4).
        self.assertEqual(len(srv.requests), 3)
        self.assertEqual(srv.requests[0]["body"]["reasoning"], {"enabled": False})
        self.assertEqual(srv.requests[1]["body"]["reasoning"], {"effort": "minimal", "exclude": True})
        self.assertEqual(srv.requests[1]["body"]["max_tokens"], 6000)
        self.assertEqual(srv.requests[2]["body"]["reasoning"], {"effort": "minimal", "exclude": True})
        self.assertEqual(srv.requests[2]["body"]["max_tokens"], 6000)

    def test_empty_truncated_reply_bumps_max_tokens_on_retry(self):
        attempts = {"n": 0}

        def truncated_then_ok(req):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return 200, {
                    "model": req["body"]["model"],
                    "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 1200, "cost": 0.0002},
                }
            return _scripted_reply(req["body"])

        with _MockOpenRouterServer(truncated_then_ok) as srv:
            with mock.patch.object(openrouter, "API_URL", srv.url), \
                 mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}):
                fighter = LLMFighter("mock/alpha")
                out = fighter.taunt({
                    "round": 1, "rounds": 3, "exchange": 1, "exchanges_per_round": 5,
                    "my_hp": 100, "opp_hp": 100, "my_specials": 2, "opp_specials": 2,
                    "my_plan": "", "history": [],
                })

        self.assertFalse(out.get("_fallback", False))
        self.assertEqual(attempts["n"], 2)
        self.assertEqual(srv.requests[0]["body"]["max_tokens"], 1200)
        self.assertEqual(srv.requests[1]["body"]["max_tokens"], 2400)
        roles = [m["role"] for m in srv.requests[1]["body"]["messages"]]
        self.assertNotIn("assistant", roles)

    def test_retries_on_429_then_succeeds(self):
        attempts = {"n": 0}

        def flaky(req):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return 429, {"error": "rate limited"}
            return _scripted_reply(req["body"])

        with _MockOpenRouterServer(flaky) as srv:
            with mock.patch.object(openrouter, "API_URL", srv.url), \
                 mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}), \
                 mock.patch.object(openrouter.time, "sleep"):
                res = openrouter.chat(
                    "mock/alpha",
                    [{"role": "user", "content": "TAUNT"}],
                    retries=3,
                )

        self.assertEqual(attempts["n"], 2)
        self.assertEqual(res["cost"], 0.0005)

    def test_401_does_not_retry(self):
        attempts = {"n": 0}

        def unauthorized(req):
            attempts["n"] += 1
            return 401, {"error": "invalid key"}

        with _MockOpenRouterServer(unauthorized) as srv:
            with mock.patch.object(openrouter, "API_URL", srv.url), \
                 mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "bad-key"}), \
                 mock.patch.object(openrouter.time, "sleep"):
                with self.assertRaises(openrouter.OpenRouterError) as ctx:
                    openrouter.chat(
                        "mock/alpha",
                        [{"role": "user", "content": "TAUNT"}],
                        retries=3,
                    )

        self.assertEqual(attempts["n"], 1)
        self.assertIn("HTTP 401", str(ctx.exception))

    def test_max_cost_triggers_no_contest(self):
        with _MockOpenRouterServer(lambda req: _scripted_reply(req["body"])) as srv:
            with mock.patch.object(openrouter, "API_URL", srv.url), \
                 mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}):
                A = LLMFighter("mock/alpha")
                B = LLMFighter("mock/beta")
                log = run_bout(A, B, seed=7, max_cost=0.0001)

        self.assertEqual(log["result"]["method"], "NO CONTEST")
        self.assertIsNone(log["result"]["winner"])


if __name__ == "__main__":
    unittest.main()
