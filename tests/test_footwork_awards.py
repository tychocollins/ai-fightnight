"""Tests for 3-range footwork, the ropes, strict move reach, named techniques,
and the 3 core Fight Night awards (KO/Fight, Bluff, Trash Talk X-poll shortlist).
"""
import json
import random
import unittest

from afl import bout, fighters, replay, rules, show, sponsors


class FootworkAndReachTest(unittest.TestCase):
    def test_strict_reach_and_whiff_counters(self):
        # STRIKE hits at MID only; whiffs at CLINCH and FAR
        self.assertTrue(rules.in_range(rules.STRIKE, rules.MID))
        self.assertFalse(rules.in_range(rules.STRIKE, rules.CLINCH))
        self.assertFalse(rules.in_range(rules.STRIKE, rules.FAR))
        # GRAPPLE hits at CLINCH only
        self.assertTrue(rules.in_range(rules.GRAPPLE, rules.CLINCH))
        self.assertFalse(rules.in_range(rules.GRAPPLE, rules.MID))
        self.assertFalse(rules.in_range(rules.GRAPPLE, rules.FAR))
        # SPECIAL hits at FAR or MID
        self.assertTrue(rules.in_range(rules.SPECIAL, rules.FAR))
        self.assertTrue(rules.in_range(rules.SPECIAL, rules.MID))
        self.assertFalse(rules.in_range(rules.SPECIAL, rules.CLINCH))
        # BLOCK works everywhere
        for r in rules.RANGES:
            self.assertTrue(rules.in_range(rules.BLOCK, r))

        # Whiff vs BLOCK -> small whiff counter
        o = rules.resolve(rules.STRIKE, rules.BLOCK, range_band=rules.FAR)
        self.assertEqual((o.dmg_to_a, o.dmg_to_b), (rules.RULES["whiff_counter"], 0))
        self.assertTrue(o.extra["whiff_a"])
        self.assertFalse(o.extra["whiff_b"])

        # Whiff vs in-range attack -> clean punish
        o2 = rules.resolve(rules.GRAPPLE, rules.STRIKE, range_band=rules.MID)
        self.assertEqual((o2.dmg_to_a, o2.dmg_to_b), (15, 0))
        self.assertTrue(o2.extra["whiff_a"])

        # Double whiff -> 0 damage stalemate
        o3 = rules.resolve(rules.STRIKE, rules.GRAPPLE, range_band=rules.FAR)
        self.assertEqual((o3.dmg_to_a, o3.dmg_to_b), (0, 0))
        self.assertTrue(o3.extra["whiff_a"] and o3.extra["whiff_b"])

    def test_ropes_trap_after_two_consecutive_retreats(self):
        # 1st retreat: MID -> FAR, not on ropes yet
        s1 = rules.step_range(rules.MID, rules.STEP_BACK, rules.HOLD, 0, 0)
        self.assertEqual(s1["range_after"], rules.FAR)
        self.assertFalse(s1["on_ropes"]["A"])
        self.assertEqual(s1["retreats"]["A"], 1)

        # 2nd retreat: now on the ropes
        s2 = rules.step_range(rules.FAR, rules.STEP_BACK, rules.STEP_IN, s1["retreats"]["A"], 0)
        self.assertTrue(s2["on_ropes"]["A"])
        self.assertFalse(s2["trapped"]["A"])

        # 3rd retreat attempt while on ropes: forced to HOLD, trapped=True
        s3 = rules.step_range(rules.MID, rules.STEP_BACK, rules.STEP_IN, s2["retreats"]["A"], 0)
        self.assertEqual(s3["effective_footwork"]["A"], rules.HOLD)
        self.assertTrue(s3["trapped"]["A"])
        self.assertTrue(s3["on_ropes"]["A"])
        self.assertEqual(s3["range_after"], rules.CLINCH)  # couldn't retreat, B stepped in!

        # STEP_IN gets fighter off the ropes
        s4 = rules.step_range(rules.CLINCH, rules.STEP_IN, rules.HOLD, s3["retreats"]["A"], 0)
        self.assertFalse(s4["on_ropes"]["A"])
        self.assertEqual(s4["retreats"]["A"], 0)

    def test_llm_bout_tracks_footwork_ropes_whiffs_and_named_techniques(self):
        turn = {"A": 0, "B": 0}

        def make_stub(side):
            def chat_fn(model, messages, **kw):
                u = messages[-1]["content"]
                if "It's your TAUNT" in u:
                    payload = {
                        "taunt": f"Stepping right into your face, turn {turn[side]}!",
                        "claimed_move": "STRIKE",
                        "private_notes": {"intent": "mind games", "inner_voice": "They look shook."},
                    }
                elif "Now LOCK IN" in u:
                    turn[side] += 1
                    if side == "A":
                        # A retreats 3 times in a row -> hits the ropes and gets trapped on ex 3
                        payload = {
                            "move": "STRIKE",
                            "footwork": "STEP_BACK",
                            "technique": "spinning backfist",
                            "private_notes": {"read": "backing out", "predicted_opponent_move": "GRAPPLE",
                                              "why": "make them miss", "inner_voice": "Stay away from me!"},
                        }
                    else:
                        payload = {
                            "move": "GRAPPLE",
                            "footwork": "STEP_IN",
                            "technique": "body lock suplex",
                            "private_notes": {"read": "they retreat", "predicted_opponent_move": "STRIKE",
                                              "why": "cut off the ring", "inner_voice": "Nowhere left to run!"},
                        }
                else:
                    payload = {"game_plan": "press", "private_notes": {"assessment": "ok", "inner_voice": "focused"}}
                return {"text": json.dumps(payload), "cost": 0.001,
                        "usage": {"prompt_tokens": 30, "completion_tokens": 25}}
            return chat_fn

        fa = fighters.LLMFighter("openai/gpt-6-luna", chat_fn=make_stub("A"))
        fb = fighters.LLMFighter("deepseek/deepseek-v4.1-flash", chat_fn=make_stub("B"))
        log = bout.run_bout(
            fa, fb, seed=5, parallel=False,
            rules={**rules.RULES, "rounds": 1, "exchanges_per_round": 3},
        )
        ex3 = log["exchanges"][2]
        # On exchange 3, A is trapped on the ropes, forced to HOLD, B steps in -> CLINCH -> A's STRIKE whiffs & B's GRAPPLE punishes!
        self.assertTrue(ex3["A"]["trapped_on_ropes"])
        self.assertEqual(ex3["A"]["footwork"], rules.HOLD)
        self.assertEqual(ex3["range"], rules.CLINCH)
        self.assertTrue(ex3["A"]["whiffed"])
        self.assertEqual(ex3["A"]["technique"], "spinning backfist")
        self.assertEqual(ex3["B"]["technique"], "body lock suplex")
        self.assertIn("trapped_on_ropes_A", ex3["tags"])
        self.assertIn("whiff_A", ex3["tags"])

        # Commentary calls out the ropes trap and named technique
        show.produce_show(log, commentator="sim")
        pbp3 = log["commentary"]["exchanges"]["3"]["play_by_play"]
        self.assertIn("TRAPPED ON THE ROPES", pbp3)
        self.assertIn("body lock suplex", pbp3)


class ThreeCoreAwardsTest(unittest.TestCase):
    def test_fight_of_the_night_fallback_and_trash_talk_x_poll_shortlist(self):
        # Build a guaranteed non-KO decision bout (1 round, 2 exchanges)
        a = fighters.SimFighter("Viper", rng=random.Random(11))
        b = fighters.SimFighter("Mirage", rng=random.Random(22))
        log = bout.run_bout(
            a, b, seed=11, parallel=False,
            rules={**rules.RULES, "rounds": 1, "exchanges_per_round": 2},
        )
        self.assertNotEqual(log["result"]["method"], "KO")

        cfg = sponsors.load_sponsor_config()
        cfg["slots"]["ko_of_the_night"]["name"] = "Apex Coffee"
        cfg["slots"]["ko_of_the_night"]["is_placeholder"] = False
        cfg["slots"]["trash_talk_of_the_night"]["name"] = "MicDrop Audio"
        cfg["slots"]["trash_talk_of_the_night"]["is_placeholder"] = False

        show.produce_show(log, commentator="sim", sponsor_cfg=cfg)
        awards = sponsors.detect_awards(log)

        # No KO -> Fight of the Night fires instead!
        self.assertIsNone(awards["ko_of_the_night"])
        self.assertIsNotNone(awards["fight_of_the_night"])

        # Trash Talk of the Night has a 3-nominee X fan poll shortlist
        tt = awards["trash_talk_of_the_night"]
        self.assertIsNotNone(tt)
        self.assertGreaterEqual(len(tt["nominees"]), 2)
        self.assertLessEqual(len(tt["nominees"]), 3)
        self.assertIn("poll_question", tt)

        # Press conference & commentary reflect Fight of the Night + Trash Talk X poll
        pc_awards = log["press_conference"]["awards"]
        self.assertIn("fight_of_the_night", pc_awards)
        self.assertIn("trash_talk_of_the_night", pc_awards)
        self.assertEqual(pc_awards["fight_of_the_night"]["presented_by"], "Apex Coffee")
        self.assertEqual(pc_awards["trash_talk_of_the_night"]["presented_by"], "MicDrop Audio")

        all_pbp = " ".join(v["play_by_play"] for v in log["commentary"]["exchanges"].values())
        self.assertIn("Fight of the Night, presented by Apex Coffee!", all_pbp)

        shown = {s["slot"]: s for s in log["sponsors_shown"]}
        self.assertEqual(shown["ko_of_the_night"]["award_label"], "Fight of the Night")
        self.assertIn("trash_talk_of_the_night", shown)

        html = replay.render_replay_html(log, sponsor_cfg=cfg)
        self.assertIn("FIGHT OF THE NIGHT", html)
        self.assertIn("TRASH TALK OF THE NIGHT", html)
        self.assertIn("range-pill", html)


if __name__ == "__main__":
    unittest.main()
