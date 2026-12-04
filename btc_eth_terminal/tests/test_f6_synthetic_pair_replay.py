"""Exercise the real F6/F7 composition on generated, nonmarket envelopes."""

import unittest
from datetime import date
from decimal import Decimal

from f6_synthetic_pair_replay import run_fixture, select, window_start
from f6_timing_placebo import FrozenDensity
from test_f4_ofi_markout import packet

DAY = date(2027, 1, 1)
START = window_start(DAY)


def fixture(*, recovery=True, missing_exit=False):
    rows = [packet(0, START, "snapshot", [("bid", "99", "10"), ("offer", "101", "1")])]
    for i in range(1800):
        q = "10"
        if recovery and i in (19, 20):
            q = "4"
        if missing_exit and i >= 25:
            q = "0.005"
        rows.append(
            packet(len(rows), START + i * 1000 + 500, "update", [("bid", "99", q)])
        )
    rows.append(packet(len(rows), START + 1800000, "update", [("bid", "99", "10")]))
    return tuple(rows)


def run(rows, **kwargs):
    inputs = (
        dict(
            source_kind="SYNTHETIC_TEST_ONLY",
            day=DAY,
            product="BTC-USD",
            density=FrozenDensity(1, 50),
        )
        | kwargs
    )
    return run_fixture(rows, **inputs)


class ReplayTests(unittest.TestCase):
    def test_both_arms_share_grid_and_exact_f7_accounting(self):
        r = run(fixture())
        self.assertEqual(r["status"], "SYNTHETIC_PAIR_OK")
        self.assertTrue(r["same_synthetic_source_and_grid_for_completed_arms"])
        for scenario in r["scenarios"].values():
            self.assertEqual(scenario["F6"]["fills"], 2)
            self.assertGreater(scenario["TIMING_PLACEBO"]["fills"], 0)
            for arm in scenario.values():
                self.assertTrue(arm["independent_f7_accounting_verified"])
                self.assertGreater(Decimal(arm["trade_costs_quote"]["fee_cost"]), 0)
        a, b = (r["scenarios"][k]["F6"] for k in ("BASE", "ADVERSE"))
        self.assertGreater(
            Decimal(a["final_cash_quote"]), Decimal(b["final_cash_quote"])
        )
        self.assertFalse(r["alpha_confirmed"])
        self.assertFalse(r["orders_enabled"])

    def test_qualified_no_trade_returns_initial_cash_and_zero_cost(self):
        r = run(fixture(recovery=False))
        for scenario in r["scenarios"].values():
            arm = scenario["F6"]
            self.assertEqual(arm["status"], "NO_TRADE")
            self.assertEqual(Decimal(arm["final_cash_quote"]), 10000)
            self.assertTrue(
                all(Decimal(x) == 0 for x in arm["trade_costs_quote"].values())
            )

    def test_residual_position_has_no_score_and_is_not_a_zero_trade(self):
        r = run(fixture(missing_exit=True))
        self.assertEqual(r["status"], "SYNTHETIC_PAIR_INCONCLUSIVE")
        self.assertEqual(
            r["scenarios"]["BASE"]["F6"],
            {"status": "INCONCLUSIVE_UNRESOLVED_OR_UNMARKED"},
        )

    def test_short_calendar_and_real_kind_refused(self):
        rows = fixture()
        with self.assertRaisesRegex(ValueError, "SESSION_COVERAGE"):
            run(rows[:-1])
        with self.assertRaisesRegex(ValueError, "SOURCE"):
            run(rows, source_kind="ARCHIVE_REPLAY")

    def test_last_15_second_entry_freeze_is_shared(self):
        for arm in ("F6", "TIMING_PLACEBO"):
            args = dict(
                arm=arm,
                start=START,
                product="BTC-USD",
                day=DAY.isoformat(),
                density=FrozenDensity(1, 1),
            )
            self.assertTrue(select(START + 1784000, True, **args))
            self.assertFalse(select(START + 1785000, True, **args))
            self.assertFalse(select(START + 1800000, True, **args))

    def test_eth_uses_its_own_frozen_quantity_and_separate_capital(self):
        rows = fixture()
        for _, _, wire in rows:
            for event in wire["events"]:
                event["product_id"] = "ETH-USD"
        r = run(rows, product="ETH-USD")
        self.assertEqual(r["status"], "SYNTHETIC_PAIR_OK")
        self.assertTrue(r["arms_use_separate_simulated_capital"])
        base = r["scenarios"]["BASE"]["F6"]
        self.assertEqual(base["fills"], 2)
        self.assertGreater(Decimal(base["trade_costs_quote"]["fee_cost"]), 0)
