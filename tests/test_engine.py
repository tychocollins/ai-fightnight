import json
import random
import unittest

from afl import balance
from afl.bout import run_bout
from afl.fighters import LLMFighter, SimFighter, parse_json
from afl.rules import BLOCK, GRAPPLE, MOVES, SPECIAL, STRIKE, payoff_matrix, resolve


class RulesTest(unittest.TestCase):
    def test_table(self):
        cases = [
            (STRIKE, GRAPPLE, 0, 15), (GRAPPLE, BLOCK, 0, 20),
            (STRIKE, BLOCK, 15, 0), (BLOCK, STRIKE, 0, 15),
            (SPECIAL, BLOCK, 0, 30), (STRIKE, SPECIAL, 0, 15),
            (GRAPPLE, SPECIAL, 0, 10), (STRIKE, STRIKE, 5, 5),
            (SPECIAL, SPECIAL, 15, 15), (BLOCK, BLOCK, 0, 0), (GRAPPLE, GRAPPLE, 0, 0),
        ]
        for a, b, da, db in cases:
            o = resolve(a, b)
            self.assertEqual((o.dmg_to_a, o.dmg_to_b), (da, db), (a, b))
            r = resolve(b, a)  # symmetric
            self.assertEqual((r.dmg_to_a, r.dmg_to_b), (db, da), (b, a))


class BalanceTest(unittest.TestCase):
    """Fails if a table change makes any move not worth playing."""

    def test_no_dominated_move(self):
        pm = payoff_matrix()
        for a in MOVES:
            for b in MOVES:
                if a != b:
                    self.assertFalse(all(pm[b][o] >= pm[a][o] for o in MOVES),
                                     f"{a} is dominated by {b}")

    def test_every_move_in_equilibrium(self):
        for allow_special, floor in ((True, 0.05), (False, 0.10)):
            mix, _ = balance.equilibrium(allow_special=allow_special, iters=50_000)
            for m, p in mix.items():
                self.assertGreaterEqual(p, floor, f"{m} share {p:.0%} (special={allow_special})")


def fake_chat(script):
    """Chat stub: returns replies from a callable(messages) -> dict."""
    def chat(model, messages, **kw):
        return {"text": json.dumps(script(model, messages)), "cost": 0.001,
                "usage": {"prompt_tokens": 100, "completion_tokens": 20}}
    return chat


def bot(model, messages):
    u = messages[-1]["content"]
    if "TAUNT" in u:
        return {"taunt": "Grapple's coming.", "claimed_move": "grapple",
                "private_notes": {"intent": "bluff"}}
    if "LOCK IN" in u:
        return {"move": "strike" if model == "x" else "block",
                "private_notes": {"read": "r", "predicted_opponent_move": "BLOCK", "why": "w"}}
    return {"game_plan": "keep going", "private_notes": {"assessment": "a"}}


class BoutTest(unittest.TestCase):
    def test_llm_bout_with_stub(self):
        A = LLMFighter("x", chat_fn=fake_chat(bot))
        B = LLMFighter("y", chat_fn=fake_chat(bot))
        log = run_bout(A, B, seed=1)
        # STRIKE into BLOCK every time: A takes 15 per exchange -> KO at 7th
        self.assertEqual(log["result"]["method"], "KO")
        self.assertEqual(log["result"]["winner"], "B")
        self.assertEqual(len(log["exchanges"]), 7)
        self.assertEqual(len(log["corners"]), 1)
        self.assertEqual(log["stats"]["A"]["bluff_pct"], 1.0)
        self.assertEqual(log["stats"]["B"]["read_pct"], 0.0)
        self.assertGreater(log["cost"]["total_usd"], 0)
        json.dumps(log)  # serializable

    def test_bad_json_retries_then_falls_back(self):
        calls = {"n": 0}
        def chat(model, messages, **kw):
            calls["n"] += 1
            return {"text": "no json here", "cost": 0, "usage": {}}
        A = LLMFighter("x", chat_fn=chat)
        out = A.lock_in({"round": 1, "rounds": 3, "exchange": 1, "exchanges_per_round": 5,
                         "my_hp": 100, "opp_hp": 100, "my_specials": 2, "opp_specials": 2,
                         "my_plan": "", "history": [], "my_taunt": "", "my_intent": ""}, "hi")
        self.assertTrue(out["_fallback"])
        self.assertIn(out["move"], (STRIKE, GRAPPLE, BLOCK))
        self.assertEqual(calls["n"], 2)

    def test_special_limit(self):
        always_special = lambda m, msgs: (
            {"move": "SPECIAL", "private_notes": {}} if "LOCK IN" in msgs[-1]["content"]
            else bot(m, msgs))
        A = LLMFighter("x", chat_fn=fake_chat(always_special))
        B = LLMFighter("y", chat_fn=fake_chat(always_special))
        log = run_bout(A, B, seed=1)
        used = log["stats"]["A"]["specials_used"]
        self.assertEqual(used, 2)
        self.assertEqual(log["exchanges"][2]["A"]["illegal_pick"], SPECIAL)

    def test_fenced_json(self):
        self.assertEqual(parse_json('```json\n{"a": 1}\n```'), {"a": 1})

    def test_sim_bouts_finish(self):
        for i in range(30):
            log = run_bout(SimFighter("a", rng=random.Random(i)),
                           SimFighter("b", rng=random.Random(i + 99)), seed=i)
            self.assertIn(log["result"]["method"], ("KO", "DECISION", "DRAW", "DOUBLE KO"))


if __name__ == "__main__":
    unittest.main()
