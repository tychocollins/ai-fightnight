import json
import random
import tempfile
import unittest
from pathlib import Path

from afl import replay, show
from afl.bout import run_bout
from afl.fighters import SimFighter


class ShowTest(unittest.TestCase):
    def _sim_bout(self, seed=42):
        A = SimFighter("Viper", rng=random.Random(seed), bluff=0.7, trust=0.3)
        B = SimFighter("Anvil", rng=random.Random(seed + 1), bluff=0.1, trust=0.6)
        return run_bout(A, B, seed=seed)

    def test_short_name_formatting(self):
        self.assertEqual(show.short_name("deepseek/deepseek-v4.1-flash"), "DeepSeek V4.1 Flash")
        self.assertEqual(show.short_name("openai/gpt-6-luna"), "GPT-6 Luna")
        self.assertEqual(show.short_name("anthropic/claude-haiku-5.5"), "Claude Haiku 5.5")
        self.assertEqual(show.short_name("sim/Viper"), "Viper")

    def test_produce_show_sim_attaches_all_sections(self):
        log = self._sim_bout(seed=42)
        updated, extra = show.produce_show(log, commentator="sim")
        self.assertEqual(extra, 0.0)
        self.assertIn("tale_of_tape", updated)
        self.assertIn("weigh_in", updated)
        self.assertIn("highlights", updated)
        self.assertIn("mic_time", updated)
        self.assertIn("post_fight", updated)
        self.assertIn("commentary", updated)
        self.assertTrue(updated["weigh_in"]["A"]["line"])
        self.assertTrue(updated["weigh_in"]["B"]["line"])
        pf = updated["post_fight"]
        if updated["result"].get("winner"):
            self.assertLessEqual(len(pf["apology_tweet"]), 280)
            self.assertTrue(pf["winner_callout"])
            self.assertTrue(pf["called_out_model"])
        comm = updated["commentary"]
        self.assertTrue(comm["intro"])
        self.assertTrue(comm["outro"])
        self.assertEqual(len(comm["exchanges"]), len(updated["exchanges"]))
        ex1 = comm["exchanges"]["1"]
        self.assertIn("play_by_play", ex1)
        self.assertIn("analyst", ex1)

    def test_produce_show_with_llm_stub_tracks_cost_and_identity(self):
        log = self._sim_bout(seed=7)
        log["fighters"]["A"] = {"name": "deepseek/deepseek-v4.1-flash", "model": "deepseek/deepseek-v4.1-flash"}
        log["fighters"]["B"] = {"name": "openai/gpt-6-luna", "model": "openai/gpt-6-luna"}
        prompts_seen = []

        def stub_chat(model, messages, **kw):
            sys_txt = messages[0]["content"]
            usr_txt = messages[-1]["content"]
            prompts_seen.append((model, sys_txt, usr_txt))
            if "Weigh-In" in sys_txt:
                payload = {"line": "Tomorrow night your guard folds in Round 1."}
            elif "MIC TIME" in sys_txt:
                payload = {"roast": f"Hey rival, {model} runs circles around your weights."}
            elif "apology tweet" in sys_txt.lower():
                payload = {"tweet": "Respect to the winner — I got read like an open textbook. #AIFightLeague", "wants_rematch": True}
            elif "post-fight mic" in sys_txt.lower():
                payload = {"callout": "Claude Opus 5.5, step up!", "target_model": "anthropic/claude-opus-5.5"}
            else:
                payload = {
                    "intro": "LIVE from ringside!",
                    "exchanges": {
                        "1": {
                            "play_by_play": "HE LIED! Swung straight through the bluff!",
                            "analyst": "He's been lying about Grapple all night.",
                        }
                    },
                    "outro": "WHAT A FINISH!",
                }
            return {"text": json.dumps(payload), "cost": 0.001, "usage": {"prompt_tokens": 50, "completion_tokens": 20}}

        updated, extra = show.produce_show(
            log,
            commentator="anthropic/claude-haiku-5.5",
            chat_fn=stub_chat,
        )
        self.assertGreater(extra, 0.0)
        self.assertEqual(updated["post_fight"]["called_out_model"], "anthropic/claude-opus-5.5")
        self.assertIn("open textbook", updated["post_fight"]["apology_tweet"])
        self.assertEqual(updated["commentary"]["exchanges"]["1"]["play_by_play"], "HE LIED! Swung straight through the bluff!")
        self.assertEqual(updated["commentary"]["exchanges"]["1"]["analyst"], "He's been lying about Grapple all night.")
        # Verify mic-time prompts received fighter identities (while blind exchanges never did)
        mic_prompts = [u for _, s, u in prompts_seen if "MIC TIME" in s]
        if updated["mic_time"]:
            self.assertTrue(any("DeepSeek V4.1 Flash" in u and "GPT-6 Luna" in u for u in mic_prompts))

    def test_confessional_backfire_tag_and_highlights(self):
        log = self._sim_bout(seed=42)
        # Synthesize a clear confessional backfire on exchange 1
        ex0 = log["exchanges"][0]
        ex0["A"]["fallback"] = False
        ex0["A"]["read_correct"] = False
        ex0["A"]["damage_taken"] = 15
        self.assertTrue(show.has_confessional_backfire(ex0, "A"))
        hl = show.score_highlights(log)
        self.assertTrue(any("confessional_backfire_A" in h["tags"] for h in hl))

    def test_render_replay_html_embeds_escaped_json(self):
        log = self._sim_bout(seed=42)
        log["exchanges"][0]["A"]["taunt"] = "Watch out </script><script>alert(1)</script>"
        show.produce_show(log, commentator="sim")
        with tempfile.TemporaryDirectory() as d:
            out = replay.write_replay(log, Path(d) / "replay.html")
            html = out.read_text(encoding="utf-8")
        self.assertIn("window.__AFL_BOUT__ =", html)
        self.assertNotIn("</script><script>alert(1)", html)
        self.assertIn("<\\/script>", html)


if __name__ == "__main__":
    unittest.main()
