"""Actual F6/F7 synthetic replay and accounting controls."""
import copy
import unittest
from decimal import Decimal

from f6_liquidity_recovery import POLICY, project
from f7_pnl_attribution import COSTS, summarize
from test_f4_ofi_markout import packet
from u2c_result_evidence import SCALE
from u2d_f7_execution_evidence import attribute, execute


def fixture():
    policy = copy.deepcopy(POLICY)
    policy.update(
        warmup_samples=2, step_ms=100, hold_ms=100, latency_ms=10,
        tolerance_ms=100, max_age_ms=1000, fee_bps="10",
        extra_slippage_bps="2", capacity_fraction="1",
    )
    rows = [
        packet(0, 1000, "snapshot", [("bid", "99", "10"), ("offer", "101", "1")])
    ]
    for t, q in [
        (1050, "10"), (1150, "10"), (1250, "4"), (1350, "8"),
        (1450, "8"), (1550, "8"), (1650, "8"), (1750, "8"),
    ]:
        rows.append(packet(len(rows), t, "update", [("bid", "99", q)]))
    return rows, policy


class ExecutionEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.rows, self.policy = fixture()

    def trace(self):
        trace = []
        report = project(self.rows, "BTC-USD", self.policy, trace=trace)
        return trace, report

    def test_actual_replay_and_nonzero_costs(self):
        evidence = execute(lambda: iter(self.rows), "BTC-USD", self.policy)
        report, f7 = summarize(self.rows, "BTC-USD", self.policy)
        bars = evidence["bars"]
        self.assertEqual(bars["fills"], 2)
        self.assertEqual(bars["exact_net_returns"], f7["returns"])
        self.assertEqual(bars["timestamps"], f7["timestamps"])
        self.assertEqual(
            Decimal(bars["final_cash"]), Decimal(report["final_cash_if_flat"])
        )
        self.assertGreater(Decimal(bars["total_quote_costs"]["fee_cost"]), 0)
        self.assertGreater(Decimal(bars["total_quote_costs"]["extra_slippage_cost"]), 0)
        self.assertGreater(Decimal(bars["total_quote_costs"]["spread_cost"]), 0)
        self.assertLessEqual(
            Decimal(bars["max_gross_quantization_error_units"]), Decimal("2.5")
        )
        for i, value in enumerate(bars["net_returns"]):
            self.assertEqual(
                value,
                (bars["gross_return_units"][i]
                 - sum(bars["cost_return_units"][k][i] for k in COSTS)) / SCALE,
            )
        self.assertTrue(evidence["f7_accounting_parity"])
        self.assertFalse(evidence["actual_fills_verified"])
        self.assertFalse(evidence["research_admitted"])
        self.assertFalse(evidence["executable_alpha_verified"])

    def test_costs_assigned_to_fill_bars_only(self):
        trace, report = self.trace()
        bars = attribute(trace, report)
        fill_times = [r["time"] for r in trace if r["kind"] in ("BUY", "SELL")]
        expected = {
            t for t in bars["timestamps"]
            if any(t - bars["interval_ms"] < f < t for f in fill_times)
        }
        actual = {
            t for i, t in enumerate(bars["timestamps"])
            if any(bars["cost_return_units"][k][i] for k in COSTS)
        }
        self.assertEqual(actual, expected)

    def test_boundary_fill_rejected(self):
        trace, report = self.trace()
        buy = next(r for r in trace if r["kind"] == "BUY")
        buy["time"] = ((buy["time"] + 99) // 100) * 100
        with self.assertRaisesRegex(ValueError, "FILL_ON_GRID_OR_OUTSIDE_BAR"):
            attribute(trace, report)

    def test_cash_tamper(self):
        trace, report = self.trace()
        next(r for r in trace if r["kind"] == "GRID")["cash"] = "1"
        with self.assertRaisesRegex(ValueError, "GRID_LEDGER"):
            attribute(trace, report)

    def test_quote_tamper(self):
        trace, report = self.trace()
        buy = next(r for r in trace if r["kind"] == "BUY")
        buy["quote"]["assumed_fee_quote"] = "0"
        with self.assertRaisesRegex(ValueError, "FILL_CASHFLOW"):
            attribute(trace, report)

    def test_missing_held_mark(self):
        trace, report = self.trace()
        row = next(r for r in trace if r["kind"] == "GRID" and Decimal(r["base"]) > 0)
        row["mid"] = None
        with self.assertRaisesRegex(ValueError, "MISSING_HELD_MARK"):
            attribute(trace, report)

    def test_trailing_fill_without_grid(self):
        trace, report = self.trace()
        sell = next(i for i, r in enumerate(trace) if r["kind"] == "SELL")
        with self.assertRaisesRegex(ValueError, "FINAL_GRID_NOT_FLAT"):
            attribute(trace[:sell + 1], report)

    def test_changed_packet_factory_rejected(self):
        calls = 0

        def factory():
            nonlocal calls
            calls += 1
            rows = copy.deepcopy(self.rows)
            if calls == 2:
                # Semantically ignored extra field still changes packet identity.
                rows[0][2]["extra"] = "changed"
            return iter(rows)

        with self.assertRaisesRegex(ValueError, "SOURCE_REPEAT_MISMATCH"):
            execute(factory, "BTC-USD", self.policy)
