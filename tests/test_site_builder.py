"""Tests for static site builder, aired=true guardrail, and secret-leak scanner."""
import json
import random
import tempfile
import unittest
from pathlib import Path

from afl import bout, fighters, show
from tools import build_site


class SiteBuilderTest(unittest.TestCase):
    def _sample_bout(self, *, aired: bool = True, title: bool = False):
        a = fighters.SimFighter("Viper", rng=random.Random(10))
        b = fighters.SimFighter("Mirage", rng=random.Random(20))
        a.model, a.name = "openai/gpt-6-luna", "openai/gpt-6-luna"
        b.model, b.name = "deepseek/deepseek-v4.1-flash", "deepseek/deepseek-v4.1-flash"
        log = bout.run_bout(a, b, seed=10, parallel=False, card={"aired": aired, "title": title})
        show.produce_show(log, commentator="sim")
        return log

    def test_validate_aired_log_rejects_unaired_and_no_contest(self):
        unaired = self._sample_bout(aired=False)
        with self.assertRaises(ValueError):
            build_site.validate_aired_log(unaired)

        nc = self._sample_bout(aired=True)
        nc["result"]["method"] = "NO CONTEST"
        with self.assertRaises(ValueError):
            build_site.validate_aired_log(nc)

        ok = self._sample_bout(aired=True)
        build_site.validate_aired_log(ok)  # should not raise

    def test_secret_scanner_catches_api_keys_and_auth_headers(self):
        with self.assertRaises(RuntimeError):
            build_site.assert_no_secrets("leaked sk-or-v1-abcdef1234567890 token")
        with self.assertRaises(RuntimeError):
            build_site.assert_no_secrets("Authorization: Bearer secret_token_123")
        with self.assertRaises(RuntimeError):
            build_site.assert_no_secrets("OPENROUTER_API_KEY=sk-test-value")
        build_site.assert_no_secrets("Safe public fight replay HTML and JSON.")

    def test_build_site_empty_aired_dir_and_with_aired_bout(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            aired_dir = tmp / "aired_logs"
            aired_dir.mkdir()
            out_empty = tmp / "site_empty"

            # 1) Empty aired_logs/ still builds a clean pre-launch site with full roster
            summary0 = build_site.build_site(aired_dir=aired_dir, out_dir=out_empty)
            self.assertEqual(summary0["aired_bouts"], 0)
            self.assertGreaterEqual(summary0["fighters_ranked"], 12)
            for fname in ("index.html", "replay.html", "rankings.html", "how-it-works.html", "rankings.json", ".nojekyll"):
                self.assertTrue((out_empty / fname).is_file(), f"missing {fname}")

            # 2) Drop one official aired title bout and rebuild
            log = self._sample_bout(aired=True, title=True)
            bid = log["bout_id"]
            (aired_dir / f"2026-12-03_{bid}.json").write_text(json.dumps(log), encoding="utf-8")

            md_path = tmp / "methodology.md"
            md_path.write_text("# Official Methodology\n\n- Blind moves\n- Elo over season\n", encoding="utf-8")

            out_live = tmp / "site_live"
            summary1 = build_site.build_site(
                aired_dir=aired_dir,
                out_dir=out_live,
                methodology_path=md_path,
            )
            self.assertEqual(summary1["aired_bouts"], 1)
            self.assertTrue((out_live / "bouts" / f"{bid}.html").is_file())
            self.assertTrue((out_live / "logs" / f"{bid}.json").is_file())

            how_html = (out_live / "how-it-works.html").read_text(encoding="utf-8")
            self.assertIn("Official Methodology", how_html)
            self.assertIn(f"logs/{bid}.json", how_html)

            snap = json.loads((out_live / "rankings.json").read_text(encoding="utf-8"))
            self.assertIsNotNone(snap["champion"])

    def test_sanitize_handles_strips_non_allowlisted_handles(self):
        cleaned = show.sanitize_handles(
            "Well played @GPT6Luna and @RandomPerson! Watch @AIFightLeague #AIFightLeague",
            fighter_names=["GPT-6 Luna", "DeepSeek V4.1 Flash"],
        )
        self.assertIn("GPT-6 Luna", cleaned)
        self.assertNotIn("@GPT6Luna", cleaned)
        self.assertNotIn("@RandomPerson", cleaned)
        self.assertIn("RandomPerson", cleaned)
        self.assertIn("@AIFightLeague", cleaned)


if __name__ == "__main__":
    unittest.main()
