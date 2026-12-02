import csv
import os
import sys
import tempfile
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("mmm", "dashboard", "utm"):
    sys.path.insert(0, os.path.join(ROOT, sub))

import build_dashboard as bd  # noqa: E402
import generate_sample_data as gen  # noqa: E402
import mmm  # noqa: E402
import utm_lint as ul  # noqa: E402


class TestTransforms(unittest.TestCase):
    def test_adstock_known_values(self):
        out = mmm.adstock(np.array([100.0, 0.0, 0.0]), 0.5)
        self.assertTrue(np.allclose(out, [100.0, 50.0, 25.0]))

    def test_adstock_zero_decay_is_identity(self):
        x = np.array([1.0, 2.0, 3.0])
        self.assertTrue(np.allclose(mmm.adstock(x, 0.0), x))

    def test_hill_half_saturation(self):
        self.assertAlmostEqual(float(mmm.hill(np.array([10.0]), 10.0, 1.0)[0]), 0.5)

    def test_hill_bounds_and_monotonic(self):
        a = np.linspace(0, 1000, 50)
        h = mmm.hill(a, 100.0, 1.5)
        self.assertTrue(np.all(h >= 0) and np.all(h < 1))
        self.assertTrue(np.all(np.diff(h) >= 0))


class TestDataChecks(unittest.TestCase):
    def test_short_history_warns(self):
        y = np.ones(40)
        w = mmm.check_data(y, {"a": np.random.default_rng(0).uniform(1, 2, 40)})
        self.assertTrue(any("weeks" in m for m in w))

    def test_flat_spend_warns(self):
        y = np.ones(120)
        w = mmm.check_data(y, {"a": np.full(120, 100.0)})
        self.assertTrue(any("barely varies" in m for m in w))

    def test_collinear_channels_warn(self):
        rng = np.random.default_rng(1)
        a = rng.uniform(50, 150, 120)
        w = mmm.check_data(np.ones(120), {"a": a, "b": a * 2 + rng.normal(0, 1, 120)})
        self.assertTrue(any("move together" in m for m in w))


class TestModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chs = ["meta", "search", "tv"]
        cls.cases = []
        for seed in (1, 2, 3, 4):
            spend, promo, rev, truth = gen.generate(156, seed)
            ctrl = {"promo": promo}
            m = mmm.MMM(cls.chs).fit(spend, rev, ctrl)
            cls.cases.append((spend, ctrl, rev, truth, m))

    def test_channel_coefficients_non_negative(self):
        for *_, m in self.cases:
            self.assertTrue(np.all(m.coef[m.n_base:] >= -1e-9))

    def test_in_sample_fit(self):
        for *_, m in self.cases:
            self.assertLess(m.train_mape, 0.05)

    def test_holdout_error(self):
        for spend, ctrl, rev, _, _ in self.cases:
            h = mmm.holdout_mape(self.chs, spend, rev, ctrl)
            self.assertIsNotNone(h)
            self.assertLess(h, 0.06)

    def test_recovery_is_in_a_loose_band(self):
        """Regression guard, not an accuracy claim. Over 8 seeds the observed per-channel
        ratio (estimated avg return / true) ranged 0.70 to 1.88. See docs/methodology.md."""
        for spend, ctrl, rev, truth, m in self.cases:
            con = m.contributions(spend, ctrl)
            for c in self.chs:
                est = con[c].sum() / spend[c].sum()
                true = truth["channels"][c]["true_avg_return_per_dollar"]
                self.assertGreater(est / true, 0.5, c)
                self.assertLess(est / true, 2.0, c)

    def test_total_attribution_close_to_truth(self):
        for spend, ctrl, rev, truth, m in self.cases:
            con = m.contributions(spend, ctrl)
            est = sum(con[c].sum() for c in self.chs)
            true = sum(truth["channels"][c]["true_total_contribution"] for c in self.chs)
            self.assertGreater(est / true, 0.7)
            self.assertLess(est / true, 1.6)

    def test_reallocation_respects_constraints(self):
        spend, ctrl, rev, _, m = self.cases[0]
        plan = mmm.greedy_reallocate(m, spend)
        cur, new = plan["current_spend"], plan["proposed_spend"]
        self.assertAlmostEqual(sum(cur.values()), sum(new.values()), places=3)
        for c in self.chs:
            self.assertLessEqual(abs(new[c] - cur[c]) / cur[c], 0.25 + 1e-9)
        self.assertGreaterEqual(plan["estimated_revenue_change"], 0.0)

    def test_missing_column_raises(self):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
            f.write("week,revenue,meta\nW1,1,1\n")
        try:
            with self.assertRaises(ValueError):
                mmm.load_csv(f.name, ["meta", "nope"])
        finally:
            os.unlink(f.name)


class TestDashboard(unittest.TestCase):
    def rows(self):
        out = []
        for w, (s, r, c) in enumerate([(100, 300, 10), (100, 300, 10), (200, 400, 20), (200, 400, 20)]):
            out.append({"week_start": f"2026-01-{w + 1:02d}", "channel": "A", "spend": float(s),
                        "impressions": 1000.0, "clicks": 100.0, "conversions": float(c), "revenue": float(r)})
        return out

    def test_kpi_math_by_hand(self):
        t = bd.totals(self.rows()[2:])
        self.assertEqual(t["spend"], 400)
        self.assertEqual(t["revenue"], 800)
        self.assertEqual(t["roas"], 2.0)
        self.assertEqual(t["cpa"], 10.0)
        self.assertEqual(t["ctr"], 0.1)
        self.assertEqual(t["cvr"], 0.2)

    def test_pct_change_and_zero_guard(self):
        self.assertAlmostEqual(bd.pct_change(150, 100), 0.5)
        self.assertIsNone(bd.pct_change(5, 0))
        self.assertIsNone(bd.safe_div(1, 0))

    def test_html_contains_expected_numbers(self):
        page = bd.build(self.rows(), window=2, title="Test <b>")
        self.assertIn("$800", page)       # latest 2 weeks revenue
        self.assertIn("2.00", page)       # ROAS
        self.assertIn("Test &lt;b&gt;", page)  # title escaped
        self.assertNotIn("http://", page.replace("http://www.w3.org", ""))

    def test_data_notes_flag_zero_spend_with_revenue(self):
        rows = self.rows()
        rows[0]["spend"] = 0.0
        notes = bd.data_notes(rows, ["a"] * 4)
        self.assertTrue(any("zero spend" in n for n in notes))


class TestUtm(unittest.TestCase):
    def setUp(self):
        self.rules = ul.DEFAULT_RULES

    def test_valid_url_passes(self):
        u = "https://x.com/?utm_source=meta&utm_medium=paid_social&utm_campaign=202603_prospecting_broad_spring"
        self.assertEqual(ul.lint_url(u, self.rules), [])

    def test_uppercase_and_spaces_flagged_and_fixed(self):
        u = "https://x.com/?utm_source=Meta&utm_medium=Paid Social&utm_campaign=202603_Prospecting_Broad_Spring"
        self.assertTrue(ul.lint_url(u, self.rules))
        fixed = ul.fix_url(u, self.rules)
        self.assertIsNotNone(fixed)
        self.assertEqual(ul.lint_url(fixed, self.rules), [])

    def test_unknown_source_needs_human(self):
        u = "https://x.com/?utm_source=facebook&utm_medium=cpc&utm_campaign=202603_a_b_c"
        self.assertTrue(ul.lint_url(u, self.rules))
        self.assertIsNone(ul.fix_url(u, self.rules))

    def test_missing_campaign_flagged(self):
        u = "https://x.com/?utm_source=newsletter&utm_medium=email"
        self.assertTrue(any(i[0] == "missing" for i in ul.lint_url(u, self.rules)))

    def test_duplicate_param_flagged(self):
        u = "https://x.com/?utm_source=google&utm_medium=cpc&utm_campaign=202603_a_b_c&utm_campaign=x"
        self.assertTrue(any(i[0] == "duplicate_param" for i in ul.lint_url(u, self.rules)))

    def test_email_in_query_flagged(self):
        u = "https://x.com/?utm_source=google&utm_medium=cpc&utm_campaign=202603_a_b_c&e=a@b.com"
        self.assertTrue(any(i[0] == "privacy" for i in ul.lint_url(u, self.rules)))

    def test_cli_exit_codes(self):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
            f.write("url\nhttps://x.com/?utm_source=newsletter&utm_medium=email\n")
        try:
            self.assertEqual(ul.main([f.name]), 1)
        finally:
            os.unlink(f.name)


if __name__ == "__main__":
    unittest.main()
