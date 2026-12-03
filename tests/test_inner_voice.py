"""Tests for symmetric opponent identity, last-exchange grudge feedback, and inner_voice."""
import json
import random
import unittest

from afl import bout, fighters, prompts, replay, show


class InnerVoiceAndIdentityTest(unittest.TestCase):
    def test_state_block_reveals_opponent_identity_and_last_exchange_grudge(self):
        view = {
            "round": 1, "rounds": 3, "exchange": 2, "exchanges_per_round": 5,
            "my_name": "GPT-6 Luna", "my_nickname": "Lunar Cipher", "my_record": "6-1-0",
            "opp_name": "DeepSeek V4.1 Flash", "opp_nickname": "The Flashpoint", "opp_record": "1-2-0",
            "my_hp": 100, "opp_hp": 85, "my_specials": 2, "opp_specials": 2,
            "my_plan": "",
            "history": [{
                "round": 1, "exchange": 1,
                "my_taunt": "Watch closely.", "my_claim": None, "my_move": "STRIKE",
                "opp_taunt": "You're predictable.", "opp_claim": "BLOCK", "opp_move": "GRAPPLE",
                "result": "You took 0, they took 15. HP now 100 vs 85.",
            }],
        }
        txt = prompts.state_block(view)
        self.assertIn("You are GPT-6 Luna, 'Lunar Cipher', 6-1-0 record.", txt)
        self.assertIn("Your opponent is DeepSeek V4.1 Flash, 'The Flashpoint', 1-2-0 record.", txt)
        self.assertIn(
            'Last exchange: DeepSeek V4.1 Flash said "You\'re predictable." and played GRAPPLE (bluffed BLOCK).',
            txt,
        )

    def test_run_bout_passes_symmetric_identity_and_captures_inner_voice(self):
        seen_prompts = {"A": [], "B": []}

        def make_stub(side):
            def chat_fn(model, messages, **kw):
                user = messages[-1]["content"]
                seen_prompts[side].append(user)
                if "It's your TAUNT" in user:
                    payload = {
                        "taunt": f"Calling STRIKE, {side}!",
                        "claimed_move": "STRIKE",
                        "private_notes": {
                            "intent": "Bluffing STRIKE, going GRAPPLE.",
                            "inner_voice": f"{side} thinks the other model is rattled already.",
                        },
                    }
                elif "Now LOCK IN" in user:
                    payload = {
                        "move": "GRAPPLE" if side == "A" else "BLOCK",
                        "private_notes": {
                            "read": "They look tense.",
                            "predicted_opponent_move": "BLOCK" if side == "A" else "STRIKE",
                            "why": "Grapple punishes block.",
                            "inner_voice": f"{side} is fuming over that smug taunt.",
                        },
                    }
                else:
                    payload = {
                        "game_plan": "Keep pressure.",
                        "private_notes": {
                            "assessment": "Too cocky.",
                            "inner_voice": f"{side} refuses to lose here.",
                        },
                    }
                return {"text": json.dumps(payload), "cost": 0.001,
                        "usage": {"prompt_tokens": 20, "completion_tokens": 20}}
            return chat_fn

        fa = fighters.LLMFighter("openai/gpt-6-luna", chat_fn=make_stub("A"))
        fb = fighters.LLMFighter("deepseek/deepseek-v4.1-flash", chat_fn=make_stub("B"))
        identities = {
            "A": {"name": "GPT-6 Luna", "nickname": "Lunar Cipher", "record": "3-0-0"},
            "B": {"name": "DeepSeek V4.1 Flash", "nickname": "The Flashpoint", "record": "1-2-0"},
        }
        log = bout.run_bout(
            fa, fb, seed=7, parallel=False, identities=identities,
            rules={**bout.RULES, "rounds": 1, "exchanges_per_round": 2},
        )

        # Both corners received the opponent's identity symmetrically
        self.assertIn("Your opponent is DeepSeek V4.1 Flash, 'The Flashpoint', 1-2-0 record.", seen_prompts["A"][0])
        self.assertIn("Your opponent is GPT-6 Luna, 'Lunar Cipher', 3-0-0 record.", seen_prompts["B"][0])
        # Second exchange includes what the opponent said & played last exchange
        self.assertTrue(any("Last exchange: DeepSeek V4.1 Flash said" in p for p in seen_prompts["A"]))
        self.assertTrue(any("Last exchange: GPT-6 Luna said" in p for p in seen_prompts["B"]))
        # inner_voice is logged in both taunt_notes and lockin_notes
        ex1 = log["exchanges"][0]
        self.assertEqual(ex1["A"]["taunt_notes"]["inner_voice"], "A thinks the other model is rattled already.")
        self.assertEqual(ex1["A"]["lockin_notes"]["inner_voice"], "A is fuming over that smug taunt.")

        # Commentator digest carries inner_voice into the booth LLM prompt
        booth_prompts = []

        def booth_stub(model, messages, **kw):
            booth_prompts.append(messages[-1]["content"])
            return {"text": json.dumps({
                "intro": "Live!",
                "exchanges": {"1": {"play_by_play": "Boom!", "analyst": "Luna is furious about that taunt."}},
                "outro": "What a bout!",
            }), "cost": 0.001, "usage": {"prompt_tokens": 30, "completion_tokens": 20}}

        comm, _ = show.generate_commentary(log, commentator_model="test/booth", chat_fn=booth_stub)
        self.assertIn("A is fuming over that smug taunt.", booth_prompts[0])
        self.assertIn("furious", comm["exchanges"]["1"]["analyst"])

    def test_sim_bout_emits_inner_voice_and_replay_prefers_it(self):
        rng = random.Random(42)
        a = fighters.SimFighter("Viper", rng=rng)
        b = fighters.SimFighter("Mirage", rng=rng)
        log = bout.run_bout(a, b, seed=42, parallel=False)
        ex0 = log["exchanges"][0]
        self.assertTrue(ex0["A"]["taunt_notes"].get("inner_voice"))
        self.assertTrue(ex0["A"]["lockin_notes"].get("inner_voice"))
        self.assertIn("Mirage", ex0["A"]["lockin_notes"]["inner_voice"])

        html = replay.render_replay_html(log)
        self.assertIn("lockin_notes.inner_voice", html)


if __name__ == "__main__":
    unittest.main()
