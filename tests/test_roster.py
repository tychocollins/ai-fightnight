import json
import random
import tempfile
import unittest
from pathlib import Path

from afl import rankings, roster, rules
from afl.bout import run_bout
from afl.fighters import SimFighter


class RosterAndBroadcastTest(unittest.TestCase):
    def test_launch_roster_has_12_models_across_3_tiers(self):
        self.assertEqual(len(roster.LAUNCH_ROSTER), 12)
        tiers = [t for t, _, _ in roster.LAUNCH_ROSTER]
        self.assertEqual(tiers.count("main"), 4)
        self.assertEqual(tiers.count("contender"), 4)
        self.assertEqual(tiers.count("undercard"), 4)

    def test_debut_fighter_with_llm_stub_preserves_real_name(self):
        def stub(model, messages, **kw):
            return {
                "text": json.dumps({
                    "fight_nickname": "Moonlight",
                    "walkout_vibe": "Cold synthwave bass with silver chimes",
                    "entrance_line": "Step into the shadow and test your guard.",
                    "outfit": {
                        "primary_color": "#1d4ed8",
                        "accent_color": "#e2e8f0",
                        "gear_style": "Midnight boxing trunks & chrome wraps",
                        "visual_description": "Deep cobalt fight shorts with silver seam lines and taped knuckles, zero emblems.",
                    },
                    "signature_special": {
                        "name": "Lunar Eclipse Slam",
                        "description": "A feinted drop-step into a crushing guard-breaking hammer.",
                        "animation_style": "lunar_eclipse_slam",
                    },
                }),
                "cost": 0.0004,
                "usage": {"prompt_tokens": 120, "completion_tokens": 90},
            }

        prof, cost = roster.debut_fighter("openai/gpt-6-luna", chat_fn=stub)
        self.assertEqual(cost, 0.0004)
        self.assertEqual(prof["real_name"], "GPT-6 Luna")
        self.assertEqual(prof["fight_nickname"], "Moonlight")
        self.assertEqual(roster.boxer_title("openai/gpt-6-luna", prof), 'GPT-6 Luna "Moonlight"')
        self.assertEqual(prof["signature_special"]["name"], "Lunar Eclipse Slam")
        self.assertIn("NO corporate", prof["outfit"]["art_prompt"])

    def test_unlocked_gear_belt_scars_and_villain_arc(self):
        db = rankings.connect(":memory:")
        # Record 3 aired bouts where A wins by KO (2+ KOs, 3 wins, high bluff %)
        # and takes title belt; B suffers KO losses -> unlocks battle scars.
        for i in range(3):
            log = {
                "bout_id": f"b{i}",
                "created_at": f"2026-12-0{i+1}T00:00:00Z",
                "fighters": {
                    "A": {"name": "openai/gpt-6-luna", "model": "openai/gpt-6-luna"},
                    "B": {"name": "deepseek/deepseek-v4.1-flash", "model": "deepseek/deepseek-v4.1-flash"},
                },
                "exchanges": [
                    {
                        "n": 1, "round": 1, "exchange": 1,
                        "A": {"claimed_move": "STRIKE", "move": "GRAPPLE", "bluffed": True, "read_correct": True, "damage_taken": 0, "hp_after": 100, "specials_left": 2, "fallback": False},
                        "B": {"claimed_move": "BLOCK", "move": "BLOCK", "bluffed": False, "read_correct": False, "damage_taken": 100, "hp_after": 0, "specials_left": 2, "fallback": False},
                        "outcome": {"kind": "a_wins", "winner": "A", "summary": "KO"},
                        "tags": ["ko"],
                    }
                ],
                "result": {"winner": "A", "method": "KO", "round": 1, "exchange": 1, "final_hp": {"A": 100, "B": 0}},
                "stats": {
                    "A": {"exchanges": 1, "damage_dealt": 100, "specials_used": 0, "calls": 1, "bluffs": 1, "opp_bluffs_faced": 0, "bluffs_read": 0},
                    "B": {"exchanges": 1, "damage_dealt": 0, "specials_used": 0, "calls": 1, "bluffs": 0, "opp_bluffs_faced": 1, "bluffs_read": 0},
                },
            }
            rankings.record_bout(db, log, aired=True, title=(i == 0))

        gear_a = roster.unlocked_gear("openai/gpt-6-luna", db=db)
        ids_a = {g["id"] for g in gear_a["items"]}
        self.assertTrue(gear_a["champion"])
        self.assertTrue(gear_a["villain"])
        self.assertIn("championship_belt", ids_a)
        self.assertIn("victory_robe", ids_a)
        self.assertIn("ko_artist_gloves", ids_a)
        self.assertIn("villain_arc", ids_a)

        gear_b = roster.unlocked_gear("deepseek/deepseek-v4.1-flash", db=db)
        ids_b = {g["id"] for g in gear_b["items"]}
        self.assertIn("battle_scars", ids_b)

        h2h = roster.head_to_head("openai/gpt-6-luna", "deepseek/deepseek-v4.1-flash", db=db)
        self.assertEqual(h2h["meetings"], 3)
        self.assertEqual(h2h["a_wins"], 3)
        self.assertIn("Rematch #4", h2h["summary"])

    def test_stipulations_modify_rules_and_tag_truth_r3(self):
        r_no_spec = rules.apply_stipulation(rules.RULES, "no_specials")
        self.assertEqual(r_no_spec["special_uses"], 0)
        self.assertIn("No Specials", rules.rules_text(r_no_spec))

        r_glass = rules.apply_stipulation(rules.RULES, "high_stakes")
        self.assertEqual(r_glass["start_hp"], 75)

        r_truth = rules.apply_stipulation(rules.RULES, "truth_r3")
        self.assertEqual(r_truth["truth_round"], 3)

        A = SimFighter("Viper", rng=random.Random(1), bluff=0.9)
        B = SimFighter("Anvil", rng=random.Random(2), bluff=0.1)
        log = run_bout(A, B, rules=r_no_spec, seed=1)
        self.assertEqual(log["stats"]["A"]["specials_used"], 0)
        self.assertEqual(log["stats"]["B"]["specials_used"], 0)

    def test_roster_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "roster.json"
            data = roster.load_roster(p)
            prof, _ = roster.debut_fighter("openai/gpt-6-luna", sim=True)
            data["fighters"]["openai/gpt-6-luna"] = prof
            roster.save_roster(data, p)
            loaded = roster.load_roster(p)
            self.assertIn("openai/gpt-6-luna", loaded["fighters"])


if __name__ == "__main__":
    unittest.main()
