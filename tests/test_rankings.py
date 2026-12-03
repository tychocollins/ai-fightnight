import json
import tempfile
import unittest
from pathlib import Path

from afl import rankings


def fake_log(bid, a, b, winner, method="DECISION", when="2026-12-04T00:00:00+00:00"):
    ex = [{
        "A": {"move": "STRIKE", "claimed_move": "GRAPPLE", "bluffed": True,
              "read_correct": True, "damage_taken": 0},
        "B": {"move": "GRAPPLE", "claimed_move": "GRAPPLE", "bluffed": False,
              "read_correct": False, "damage_taken": 15},
    }]
    return {"bout_id": bid, "created_at": when,
            "fighters": {"A": {"name": a, "model": a}, "B": {"name": b, "model": b}},
            "result": {"winner": winner, "method": method, "round": 3, "exchange": 5},
            "exchanges": ex}


class RankingsTest(unittest.TestCase):
    def setUp(self):
        self.db = rankings.connect(":memory:")

    def test_elo_math(self):
        a, b = rankings.elo_update(1500, 1500, 1.0)
        self.assertAlmostEqual(a, 1516)
        self.assertAlmostEqual(b, 1484)
        a, b = rankings.elo_update(1500, 1500, 0.5)
        self.assertAlmostEqual(a, 1500)

    def test_record_and_idempotent(self):
        r = rankings.record_bout(self.db, fake_log("b1", "x", "y", "A"))
        self.assertEqual(r["elo"], {"x": 16.0, "y": -16.0})
        r = rankings.record_bout(self.db, fake_log("b1", "x", "y", "A"))
        self.assertIn("skipped", r)
        st = {s["model"]: s for s in rankings.standings(self.db)}
        self.assertEqual(st["x"]["record"], "1-0-0")
        self.assertEqual(st["y"]["record"], "0-1-0")
        self.assertEqual(st["x"]["bluff_pct"], 1.0)
        self.assertEqual(st["y"]["bluff_pct"], 0.0)
        self.assertEqual(st["y"]["bluff_read_pct"], 0.0)

    def test_rehearsal_and_no_contest_dont_count(self):
        rankings.record_bout(self.db, fake_log("r1", "x", "y", "A"), aired=False)
        rankings.record_bout(self.db, fake_log("n1", "x", "y", None, "NO CONTEST"))
        st = {s["model"]: s for s in rankings.standings(self.db)}
        self.assertEqual(st["x"]["elo"], 1500)
        self.assertEqual(st["x"]["bouts"], 0)
        st = {s["model"]: s for s in rankings.standings(self.db, include_rehearsals=True)}
        self.assertEqual(st["x"]["stat_bouts"], 1)

    def test_belt(self):
        R = lambda *a, **k: rankings.record_bout(self.db, fake_log(*a), title=True, **k)
        self.assertIn("vacant", R("t1", "x", "y", "A")["belt"])
        self.assertEqual(rankings.champion(self.db), "x")
        self.assertIn("defends", R("t2", "x", "z", None, "DRAW")["belt"])
        self.assertIn("takes the title", R("t3", "z", "x", "A")["belt"])
        self.assertEqual(rankings.champion(self.db), "z")
        with self.assertRaises(ValueError):
            R("t4", "x", "y", "A")  # champion not in the fight
        # non-title win over the champ doesn't move the belt
        rankings.record_bout(self.db, fake_log("n2", "y", "z", "A"))
        self.assertEqual(rankings.champion(self.db), "z")

    def test_rebuild_matches(self):
        with tempfile.TemporaryDirectory() as d:
            files = []
            for i, (a, b, w) in enumerate([("x", "y", "A"), ("y", "z", "B"), ("z", "x", "A")]):
                log = fake_log(f"b{i}", a, b, w, when=f"2026-12-0{i+1}T00:00:00+00:00")
                log["card"] = {"aired": True, "title": i == 0}
                p = Path(d) / f"{i}.json"
                p.write_text(json.dumps(log))
                files.append(p)
                rankings.record_bout(self.db, log, aired=True, title=i == 0)
            db2 = rankings.rebuild(Path(d) / "r.db", reversed(files))
            self.assertEqual([(r["model"], r["elo"]) for r in rankings.standings(self.db)],
                             [(r["model"], r["elo"]) for r in rankings.standings(db2)])
            self.assertEqual(rankings.champion(db2), "x")

    def test_nicknames(self):
        for i in range(3):
            rankings.record_bout(self.db, fake_log(f"b{i}", "x", "y", "A"))
        given = rankings.assign_nicknames(self.db)
        self.assertEqual(given["x"], "The Snake")
        rankings.set_nickname(self.db, "x", "The Viper")
        given = rankings.assign_nicknames(self.db)
        self.assertNotIn("x", given)
        st = {s["model"]: s for s in rankings.standings(self.db)}
        self.assertEqual(st["x"]["nickname"], "The Viper")


if __name__ == "__main__":
    unittest.main()
