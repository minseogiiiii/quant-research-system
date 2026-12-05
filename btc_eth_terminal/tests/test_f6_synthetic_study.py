"""Synthetic-only raw packet to paired-inference contract and witnesses."""

import unittest
from datetime import timedelta
from decimal import ROUND_CEILING, Decimal, localcontext

from f6_liquidity_recovery import project
from f6_synthetic_study import FixtureDay, run_study
from f6_timing_placebo import PRODUCTS, FrozenDensity
from test_f4_ofi_markout import packet
from test_f6_synthetic_pair_replay import DAY, START, fixture, run
from test_u2d_f7_execution_evidence import fixture as accounting_fixture
from u2c_result_evidence import SCALE
from u2d_f7_execution_evidence import attribute, session_units


def days():
    out = []
    for i in range(30):
        day = DAY + timedelta(days=i)
        payloads = {}
        for product in PRODUCTS:
            payloads[product] = tuple(
                packet(
                    j,
                    stamp + i * 86_400_000,
                    evt["type"],
                    [
                        (x["side"], x["price_level"], x["new_quantity"])
                        for x in evt["updates"]
                    ],
                    product=product,
                )
                for j, stamp, wire in fixture(recovery=i % 3 == 0)
                for evt in wire["events"]
            )
        out.append(FixtureDay(day, payloads))
    return tuple(out)


def study(rows, **overrides):
    return run_study(
        rows,
        **(
            dict(
                frozen_start=DAY,
                source_kind="SYNTHETIC_TEST_ONLY",
                densities=dict.fromkeys(PRODUCTS, FrozenDensity(1, 50)),
                assumptions_allow_inference=True,
            )
            | overrides
        ),
    )


class SyntheticStudyTests(unittest.TestCase):
    def test_exact_drawdown_units_boundary_and_even_net_ties(self):
        initial = Decimal(7)
        self.assertEqual(
            session_units(initial, initial, Decimal("0.14"))["drawdown_units"],
            SCALE // 50,
        )
        self.assertEqual(
            session_units(initial, initial, Decimal("0.14000000000000001"))[
                "drawdown_units"
            ],
            SCALE // 50 + 1,
        )
        self.assertEqual(session_units(2 * SCALE, 2 * SCALE - 1, 0)["net_units"], 0)
        self.assertEqual(session_units(2 * SCALE, 2 * SCALE - 3, 0)["net_units"], -2)

    def test_mark_drawdown_has_independent_witness_and_legacy_is_unchanged(self):
        rows, policy = accounting_fixture()
        trace = []
        report = project(rows, "BTC-USD", policy, trace=trace)
        legacy = attribute(trace, report)
        scored = attribute(trace, report, session_score=True)
        score = scored.pop("session_score")
        self.assertEqual(legacy, scored)
        with localcontext() as ctx:
            ctx.prec = 80
            marks = [
                Decimal(r["cash"]) + Decimal(r["base"]) * Decimal(r["mid"] or "0")
                for r in trace
                if r["kind"] == "GRID"
            ]
            worst = max(a - b for i, a in enumerate(marks) for b in marks[i:])
            self.assertGreater(worst, 0)
            self.assertEqual(
                score["drawdown_units"],
                int(
                    (worst * SCALE / marks[0]).to_integral_value(rounding=ROUND_CEILING)
                ),
            )
            self.assertEqual(
                score["net_units"], round((marks[-1] - marks[0]) * SCALE / marks[0])
            )

    def test_no_trade_differs_from_stale_or_unresolved(self):
        clean = run(fixture(recovery=False), score=True)
        self.assertEqual(
            clean["scenarios"]["BASE"]["F6"]["session_score"],
            {
                "net_units": 0,
                "drawdown_units": 0,
                "fresh_grid_decisions": 1800,
            },
        )
        stale = (
            packet(0, START, "snapshot", [("bid", "99", "10"), ("offer", "101", "1")]),
            packet(1, START + 1_800_000, "update", [("bid", "99", "10")]),
        )
        for rows in (stale, fixture(missing_exit=True)):
            replay = run(rows, score=True)
            self.assertEqual(replay["status"], "SYNTHETIC_PAIR_INCONCLUSIVE")
            self.assertNotIn("session_score", replay["scenarios"]["BASE"]["F6"])

    def test_calendars_and_source_fail_closed_without_replay(self):
        self.assertEqual(study(())["status"], "INCONCLUSIVE_MISSING_DAYS")
        self.assertEqual(
            study((), assumptions_allow_inference=False)["status"],
            "INCONCLUSIVE_ASSUMPTIONS",
        )
        with self.assertRaisesRegex(ValueError, "SYNTHETIC_ONLY"):
            study((), source_kind="REAL_MARKET")
        window = tuple(
            FixtureDay(DAY + timedelta(days=i), dict.fromkeys(PRODUCTS, ()))
            for i in range(30)
        )
        self.assertEqual(
            study((window[1], *window[1:]))["status"],
            "INCONCLUSIVE_CALENDAR_OR_QUALIFICATION",
        )
        with self.assertRaisesRegex(ValueError, "PRODUCT_COVERAGE"):
            study((FixtureDay(DAY, {"BTC-USD": ()}), *window[1:]))

    def test_thirty_day_end_to_end_rejects_cost_drag_and_all_eight_are_paired(self):
        r = study(days())
        self.assertEqual(r["status"], "SYNTHETIC_REJECTED")
        self.assertEqual(r["paired_days"], 30)
        self.assertEqual(len(r["synthetic_session_source_sha256"]), 64)
        self.assertEqual(len(r["raw_day_sum_units"]), 8)
        for label, total in r["raw_day_sum_units"].items():
            if label.endswith("vs_CASH"):
                self.assertLess(total, 0)
        self.assertFalse(r["alpha_confirmed"])
        self.assertFalse(r["oos_approved"])
        self.assertFalse(r["execution_authorized"])


if __name__ == "__main__":
    unittest.main()
