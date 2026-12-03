"""Actual original H9 reruns, synthetic evidence only."""
import copy
import unittest

from f8a_h9_runtime_analytics import run
from test_h9_portfolio import fixture


class RuntimeAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.rows, self.signals, self.policy = fixture()
        self.policy.update(fee_bps="10", extra_slippage_bps="2")
        self.stress = {"fee_bps": "20", "extra_slippage_bps": "4"}

    def evaluate(self, **kwargs):
        return run(
            lambda: iter(self.rows), self.signals, self.policy,
            initial_cash="500", fixture=True, **kwargs,
        )

    def test_original_fincept_and_stress_rerun(self):
        r = self.evaluate(cost_cases=[self.stress])
        self.assertEqual(len(r["cases"]), 2)
        a, b = r["cases"]
        self.assertEqual(len(a["scenarios"]), 4)
        self.assertEqual(len(b["scenarios"]), 4)
        x, y = a["scenarios"][0], b["scenarios"][0]
        self.assertTrue(x["metrics"]["metric_parity"])
        self.assertLess(y["net_cash_return"], x["net_cash_return"])
        self.assertLess(y["delta_net_cash_return_vs_baseline"], 0)
        self.assertIsNone(x["metrics"]["annualized_sample_sharpe"])
        self.assertIsNone(x["metrics"]["return_var_95"])
        self.assertIsNone(x["bootstrap"])
        self.assertIsNone(r["dsr"])
        self.assertIsNone(r["pbo"])
        self.assertIsNone(r["walk_forward"])
        self.assertFalse(r["selection_performed"])
        self.assertFalse(r["research_admitted"])
        self.assertFalse(r["executable_alpha_verified"])

    def test_ineligible_scenarios_retained(self):
        r = self.evaluate(cost_cases=[self.stress])
        for case in r["cases"]:
            for row in case["scenarios"][2:]:
                self.assertEqual(row["reason"], "UNRESOLVED_POSITION")
                self.assertIsNone(row["metrics"])
                self.assertIsNone(row["delta_net_cash_return_vs_baseline"])

    def test_numeric_duplicate_cost_rejected(self):
        with self.assertRaisesRegex(ValueError, "DUPLICATE_CASE"):
            self.evaluate(cost_cases=[{
                "fee_bps": "10.0", "extra_slippage_bps": "2.00"
            }])

    def test_case_bound(self):
        with self.assertRaisesRegex(ValueError, "CASE_BOUND"):
            self.evaluate(cost_cases=[self.stress] * 3)

    def test_cross_case_input_change_rejected(self):
        calls = 0

        def factory():
            nonlocal calls
            calls += 1
            rows = copy.deepcopy(self.rows)
            if calls > 2:
                rows[0][2]["ignored_test_field"] = True
            return iter(rows)

        with self.assertRaisesRegex(ValueError, "CROSS_CASE_SOURCE"):
            run(
                factory, self.signals, self.policy, cost_cases=[self.stress],
                initial_cash="500", fixture=True,
            )

    def test_synthetic_block_bootstrap_uses_original_witness(self):
        _, last, wire = self.rows[-1]
        for t in range(last + 100, 22000, 100):
            self.rows.append((len(self.rows), t, copy.deepcopy(wire)))
        r = self.evaluate()
        row = r["cases"][0]["scenarios"][0]
        self.assertGreaterEqual(row["observations"], 200)
        self.assertEqual(row["bootstrap_status"], "SYNTHETIC_DIAGNOSTIC_ONLY")
        self.assertTrue(row["bootstrap"]["scalar_path_parity"])
        self.assertIsNone(row["metrics"]["annualized_sample_sharpe"])
        self.assertFalse(r["oos_approved"])

    def test_development_short_window_does_not_bootstrap(self):
        _, last, wire = self.rows[-1]
        for t in range(last + 100, 22000, 100):
            self.rows.append((len(self.rows), t, copy.deepcopy(wire)))
        r = run(
            lambda: iter(self.rows), self.signals, self.policy,
            initial_cash="500",
        )
        row = r["cases"][0]["scenarios"][0]
        self.assertEqual(row["bootstrap_status"], "INSUFFICIENT_DURATION")
        self.assertIsNone(row["bootstrap"])
        self.assertEqual(r["source_kind"], "UNVERIFIED_INPUT")
