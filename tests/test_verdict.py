"""No verdict without prices: a model missing from the table means "unknown", never "lean"."""

import json
import os
import tempfile
import unittest

from spend_teardown.pricing import Pricing
from spend_teardown.report import render
from tests import fixtures as fx
from tests.test_privacy_and_cli import run_cli

# Words that would tell the reader what to do with their money.
VERDICTS = ("reasonably lean", "unlikely to pay", "worth applying")


class VerdictTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def scan(self, name, lines):
        root = os.path.join(self.tmp.name, name)
        fx.write(root, fx.session_file(), lines)
        out = os.path.join(self.tmp.name, name + ".json")
        code, text, err = run_cli(["scan", "--root", root, "--since", "2026-11-01", "--until", "2026-11-10",
                                   "--tz", "UTC", "--out", out, "--salt-file", os.path.join(self.tmp.name, "salt")])
        self.assertEqual(code, 0, err)
        with open(out, encoding="utf-8") as fh:
            return json.load(fh), text, out

    def assert_unknown(self, export, report):
        for phrase in VERDICTS:
            self.assertNotIn(phrase, report)
        self.assertIn("Verdict: unknown", report)
        self.assertIsNone(export["projection"]["meets_gate"])

    def test_only_unpriced_models_give_no_numbers_and_no_verdict(self):
        export, report, _ = self.scan("unpriced", [
            fx.assistant(0, "a", model="mystery-model", cw1h=100_000),
            fx.assistant(1, "b", model="mystery-model", cr=100_000),
        ])
        self.assert_unknown(export, report)
        self.assertIn("mystery-model", report)
        self.assertIsNone(export["projection"]["projected_savings_pct"])
        self.assertIsNone(export["projection"]["projected_savings_usd"])
        self.assertNotIn("$0.00", report)
        self.assertNotIn("0.0%", report)

    def test_mixed_data_gives_no_verdict(self):
        export, report, _ = self.scan("mixed", [
            fx.assistant(0, "a", cw1h=100_000),
            fx.assistant(1, "b", cr=100_000),
            fx.assistant(2, "c", model="mystery-model", cr=300_000),
        ])
        self.assert_unknown(export, report)
        # the priced part is still shown, and labelled as such
        self.assertGreater(export["projection"]["projected_savings_pct"], 0)
        self.assertIn("priced part only", report)

    def test_one_small_unpriced_record_is_enough(self):
        lines = [fx.assistant(i, "m%d" % i, cr=150_000) for i in range(40)]
        lines.append(fx.assistant(50, "x", model="mystery-model", inp=5, out=5))
        export, report, _ = self.scan("tiny", lines)
        self.assertLess(export["projection"]["unpriced_token_share"], 0.001)
        self.assert_unknown(export, report)

    def test_fully_priced_data_still_gets_a_verdict(self):
        export, report, _ = self.scan("priced", [fx.assistant(0, "a", cr=30_000)])
        self.assertIs(export["projection"]["meets_gate"], False)
        self.assertIn("reasonably lean", report)
        self.assertNotIn("Verdict: unknown", report)

    def test_team_with_one_unpriced_member_gets_no_verdict(self):
        _, _, priced = self.scan("a", [fx.assistant(0, "a", cr=30_000)])
        _, _, unpriced = self.scan("b", [fx.assistant(0, "b", model="mystery-model", cr=30_000)])
        team = os.path.join(self.tmp.name, "team.json")
        code, report, err = run_cli(["merge", priced, unpriced, "-o", team])
        self.assertEqual(code, 0, err)
        with open(team, encoding="utf-8") as fh:
            self.assert_unknown(json.load(fh), report)

    def test_old_export_with_a_verdict_is_rendered_as_unknown(self):
        export, _, _ = self.scan("old", [fx.assistant(0, "a", model="mystery-model", cr=30_000)])
        # shape written by 0.2.0
        export["projection"].update(meets_gate=False, projected_savings_pct=0.0, projected_savings_usd=0.0,
                                    per_mechanism_pct={k: 0.0 for k in export["projection"]["per_mechanism_pct"]})
        report = render(export)
        self.assertNotIn("reasonably lean", report)
        self.assertIn("Verdict: unknown", report)


class CurrentModelPriceTests(unittest.TestCase):
    """https://platform.claude.com/docs/en/about-claude/pricing, read 2026-12-24."""

    def test_opus_5_6(self):
        self.assertEqual(Pricing.load().get("claude-opus-5-6"),
                         dict(input=4.0, output=20.0, cache_write_1h=8.0, cache_write_5m=5.0, cache_read=0.2))

    def test_sonnet_5_6(self):
        self.assertEqual(Pricing.load().get("claude-sonnet-5-6"),
                         dict(input=2.0, output=10.0, cache_write_1h=4.0, cache_write_5m=2.5, cache_read=0.1))


if __name__ == "__main__":
    unittest.main()
