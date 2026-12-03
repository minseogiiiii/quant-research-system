"""Shared capital, rejected scenarios and cost evidence on original H9."""
import copy
import unittest
from decimal import Decimal

from f7_pnl_attribution import COSTS
from h9_portfolio import simulate
from test_h9_portfolio import fixture
from u2c_result_evidence import SCALE
from u2g_h9_portfolio_evidence import account, execute


class H9EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.rows, self.signals, self.policy = fixture()
        self.policy.update(fee_bps="10", extra_slippage_bps="2")

    def run_case(self, cash):
        return execute(
            lambda: iter(self.rows), self.signals, self.policy, initial_cash=cash
        )

    def test_shared_cash_and_retained_unresolved(self):
        r = self.run_case("150")
        a, b, c, d = r["scenarios"]
        self.assertTrue(r["original_h9_parity"])
        self.assertEqual(a["status"], "ACCOUNTING_VERIFIED")
        self.assertEqual(b["status"], "ACCOUNTING_VERIFIED")
        for row in (c, d):
            self.assertEqual(row["reason"], "UNRESOLVED_POSITION")
            self.assertIsNone(row["bars"])
        original = simulate(self.rows, self.signals, self.policy, initial_cash="150")
        self.assertEqual(
            Decimal(a["bars"]["final_cash"]),
            Decimal(original["portfolios"][0]["ending_cash"]),
        )
        self.assertEqual(original["portfolios"][0]["counts"]["cash_rejected"], 1)
        self.assertFalse(r["research_admitted"])
        self.assertFalse(r["selection_performed"])

    def test_two_products_one_capital_and_fee_identity(self):
        a = self.run_case("500")["scenarios"][0]["bars"]
        b = self.run_case("500")["scenarios"][1]["bars"]
        self.assertGreater(
            Decimal(a["total_quote_costs"]["fee_cost"]),
            Decimal(b["total_quote_costs"]["fee_cost"]),
        )
        self.assertEqual(Decimal(a["total_quote_costs"]["spread_cost"]), 4)
        self.assertEqual(Decimal(b["total_quote_costs"]["spread_cost"]), 2)
        for i, value in enumerate(a["net_returns"]):
            self.assertEqual(
                value,
                (a["gross_return_units"][i]
                 - sum(a["cost_return_units"][k][i] for k in COSTS)) / SCALE,
            )

    def test_trace_has_no_effect_on_original_report(self):
        trace = []
        r = simulate(
            self.rows, self.signals, self.policy,
            trace_sink=lambda key, row: trace.append((key, row)),
        )
        self.assertEqual(r, simulate(self.rows, self.signals, self.policy))
        self.assertTrue(trace)

    def test_tampered_cash_mark_rejected(self):
        trace = []
        r = simulate(
            self.rows, self.signals, self.policy,
            trace_sink=lambda key, row: trace.append((key, row)),
        )
        rows = [row for key, row in trace if key == (100, False)]
        next(x for x in rows if x["kind"] == "GRID")["cash"] = "1"
        with self.assertRaisesRegex(ValueError, "GRID_LEDGER"):
            account(rows, r["portfolios"][0], 100)

    def test_tampered_fee_rejected(self):
        trace = []
        r = simulate(
            self.rows, self.signals, self.policy,
            trace_sink=lambda key, row: trace.append((key, row)),
        )
        rows = [row for key, row in trace if key == (100, False)]
        next(x for x in rows if x["kind"] == "FILL")["quote"]["assumed_fee_quote"] = "0"
        with self.assertRaisesRegex(ValueError, "CASHFLOW"):
            account(rows, r["portfolios"][0], 100)

    def test_repeat_source_mismatch(self):
        calls = 0

        def factory():
            nonlocal calls
            calls += 1
            rows = copy.deepcopy(self.rows)
            if calls == 2:
                rows[0][2]["ignored"] = True
            return iter(rows)

        with self.assertRaisesRegex(ValueError, "SOURCE_REPEAT_MISMATCH"):
            execute(factory, self.signals, self.policy)

    def test_duplicate_scenario_rejected(self):
        self.policy["horizons_ms"] = [100, 100]
        with self.assertRaisesRegex(ValueError, "POLICY_BOUND"):
            self.run_case("500")
