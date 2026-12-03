import json
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from afl import replay, show, sponsors
from afl.bout import run_bout
from afl.fighters import SimFighter


class SponsorsAndCommissionerTest(unittest.TestCase):
    def _ko_bluff_bout(self):
        # Find a deterministic sim bout that has both a KO and a bluff_landed
        for seed in range(1, 50):
            A = SimFighter("Viper", rng=random.Random(seed), bluff=0.7, trust=0.3)
            B = SimFighter("Anvil", rng=random.Random(seed + 1), bluff=0.1, trust=0.6)
            log = run_bout(A, B, seed=seed)
            awards = sponsors.detect_awards(log)
            if awards["ko_of_the_night"] and awards["bluff_of_the_night"]:
                return log
        self.fail("Could not find a sim bout with both KO and bluff_landed")

    def test_default_sponsors_json_has_all_7_slots_and_house_fallback(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DONATION_URL", None)
            cfg = sponsors.load_sponsor_config(embed_images=True)

        self.assertEqual(set(cfg["slots"].keys()), set(sponsors.SLOTS))
        self.assertEqual(cfg["donation_url"], "")
        self.assertEqual(cfg["donation_short_url"], "")
        for slot in sponsors.SLOTS:
            s = cfg["slots"][slot]
            self.assertTrue(s["is_placeholder"])
            self.assertEqual(s["name"], "@AIFightLeague")
        # House SVG assets embed cleanly as data URIs
        self.assertTrue(cfg["slots"]["mat_center"]["image_data_uri"].startswith("data:image/svg+xml;base64,"))
        self.assertTrue(cfg["slots"]["corner_red"]["image_data_uri"].startswith("data:image/svg+xml;base64,"))
        self.assertTrue(cfg["slots"]["corner_blue"]["image_data_uri"].startswith("data:image/svg+xml;base64,"))

    def test_active_sponsor_overrides_placeholder_and_donation_env(self):
        with tempfile.TemporaryDirectory() as d:
            cfg_path = Path(d) / "sponsors.json"
            cfg_path.write_text(json.dumps({
                "league_handle": "@AIFightLeague",
                "donation_url": "",
                "slots": {
                    "ko_of_the_night": {
                        "name": "Acme Espresso",
                        "image": "",
                        "url": "https://example.com/acme",
                        "tagline": "Wake up the canvas",
                        "active": True,
                    },
                    "ropes": {
                        "name": "Inactive Brand",
                        "active": False,
                    },
                },
            }))
            with mock.patch.dict(os.environ, {"DONATION_URL": "https://ko-fi.com/aifightleague/"}):
                cfg = sponsors.load_sponsor_config(cfg_path)

        self.assertFalse(cfg["slots"]["ko_of_the_night"]["is_placeholder"])
        self.assertEqual(cfg["slots"]["ko_of_the_night"]["name"], "Acme Espresso")
        self.assertTrue(cfg["slots"]["ropes"]["is_placeholder"])
        self.assertEqual(cfg["slots"]["ropes"]["name"], "@AIFightLeague")
        self.assertEqual(cfg["donation_url"], "https://ko-fi.com/aifightleague/")
        self.assertEqual(cfg["donation_short_url"], "ko-fi.com/aifightleague")

    def test_sponsors_shown_and_once_only_award_commentary(self):
        log = self._ko_bluff_bout()
        cfg = sponsors.load_sponsor_config()
        cfg["slots"]["ko_of_the_night"]["name"] = "Iron Roasters"
        cfg["slots"]["ko_of_the_night"]["is_placeholder"] = False
        cfg["slots"]["bluff_of_the_night"]["name"] = "Velvet Cards"
        cfg["slots"]["bluff_of_the_night"]["is_placeholder"] = False

        show.produce_show(log, commentator="sim", sponsor_cfg=cfg)

        shown_slots = {s["slot"]: s for s in log["sponsors_shown"]}
        for required in ("mat_center", "ropes", "corner_red", "corner_blue", "round_card",
                         "ko_of_the_night", "bluff_of_the_night"):
            self.assertIn(required, shown_slots)
        self.assertEqual(shown_slots["ko_of_the_night"]["name"], "Iron Roasters")
        self.assertEqual(shown_slots["bluff_of_the_night"]["name"], "Velvet Cards")

        # Verify each sponsored award is read ONCE on its exact exchange and nowhere else
        ko_n = str(shown_slots["ko_of_the_night"]["exchange_n"])
        bluff_n = str(shown_slots["bluff_of_the_night"]["exchange_n"])
        ex_comm = log["commentary"]["exchanges"]
        ko_mentions = [k for k, v in ex_comm.items() if "Iron Roasters" in v["play_by_play"]]
        bluff_mentions = [k for k, v in ex_comm.items() if "Velvet Cards" in v["play_by_play"]]
        self.assertEqual(ko_mentions, [ko_n])
        self.assertEqual(bluff_mentions, [bluff_n])
        self.assertIn("KO of the Night, presented by Iron Roasters!", ex_comm[ko_n]["play_by_play"])
        self.assertIn("Bluff of the Night, presented by Velvet Cards!", ex_comm[bluff_n]["play_by_play"])

    def test_commissioner_press_conference_and_html_pages(self):
        log = self._ko_bluff_bout()
        cfg = sponsors.load_sponsor_config(embed_images=True)
        show.produce_show(log, commentator="sim", sponsor_cfg=cfg)

        pc = log["press_conference"]
        self.assertEqual(pc["commissioner"], "The Commissioner")
        self.assertTrue(pc["headline"])
        self.assertTrue(pc["review"])
        self.assertTrue(pc["loser_roast"])
        self.assertIn("ko_of_the_night", pc["awards"])
        self.assertIn("bluff_of_the_night", pc["awards"])
        self.assertTrue(pc["next_matchup"]["pitch"])

        replay_html = replay.render_replay_html(log, sponsor_cfg=cfg)
        self.assertIn("window.__AFL_SPONSORS__ =", replay_html)
        self.assertIn("arena-ring-bar", replay_html)
        self.assertIn("Support the league", replay_html)

        rankings_html = replay.render_rankings_html({"standings": [], "champion": None, "contender": None}, sponsor_cfg=cfg)
        self.assertIn("window.__AFL_SPONSORS__ =", rankings_html)
        self.assertIn("Support the league", rankings_html)


if __name__ == "__main__":
    unittest.main()
