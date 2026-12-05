"""No real returns: independent scalar recurrence and synthetic decision gates."""

import unittest
from dataclasses import replace
from datetime import date, timedelta
from unittest.mock import patch

import numpy as np
from f6_synthetic_paired_gate import (
    CELLS,
    DAYS,
    DRAWDOWN_LIMIT,
    Day,
    SessionScore,
    evaluate,
)
from stationary_index_paths import stationary_indices

START = date(2027, 1, 1)


def grid():
    return [
        Day(
            START + timedelta(days=i),
            True,
            dict.fromkeys(CELLS, SessionScore(10, 5, 0)),
        )
        for i in range(DAYS)
    ]


def run(rows, **kwargs):
    defaults = dict(
        frozen_start=START,
        source_kind="SYNTHETIC_TEST_ONLY",
        assumptions_allow_inference=True,
    )
    return evaluate(rows, **(defaults | kwargs))


class PairedTests(unittest.TestCase):
    def test_paths_match_old_scalar_recurrence(self):
        n, sims, horizon, seed, block = 13, 5, 31, 8843, 4
        rng = np.random.default_rng(seed)
        restart = rng.random((sims, horizon)) < 1 / block
        starts = rng.integers(0, n, size=(sims, horizon))
        expected = []
        for i in range(sims):
            row = []
            for j in range(horizon):
                if not row or restart[i, j]:
                    row.append(int(starts[i, j]))
                else:
                    row.append((row[-1] + 1) % n)
            expected.append(row)
        self.assertEqual(
            stationary_indices(n, sims, horizon, seed, block).tolist(), expected
        )
        with self.assertRaisesRegex(ValueError, "STATIONARY_INDEX_BOUNDS"):
            stationary_indices(13, 1_000_000, 31, seed, block)

    def test_exact_bounds_and_no_promotion_even_if_mechanics_pass(self):
        r = run(grid())
        self.assertEqual(r["status"], "SYNTHETIC_MECHANICS_PASS")
        self.assertEqual(r["bootstrap_rank"], 125)
        self.assertEqual(len(r["bootstrap_lower_day_sum_units"]["5"]), 8)
        for key, value in r["raw_day_sum_units"].items():
            self.assertEqual(value, 300 if key.endswith("CASH") else 150)
            self.assertTrue(
                all(
                    b[key] == value for b in r["bootstrap_lower_day_sum_units"].values()
                )
            )
        for key in (
            "external_provenance_verified",
            "oos_approved",
            "alpha_confirmed",
            "execution_authorized",
        ):
            self.assertFalse(r[key])

    def test_strictly_positive_requires_adverse_and_placebo(self):
        rows = grid()
        for day in rows:
            day.scores["ETH-USD", "ADVERSE"] = SessionScore(10, 10, 0)
        r = run(rows)
        self.assertEqual(r["status"], "SYNTHETIC_REJECTED")
        self.assertTrue(r["drawdown_gate"])
        self.assertEqual(
            r["bootstrap_lower_day_sum_units"]["3"]["ETH-USD/ADVERSE/vs_PLACEBO"], 0
        )

    def test_risk_gate_cannot_be_waived_by_positive_bounds(self):
        rows = grid()
        rows[-1].scores["BTC-USD", "BASE"] = SessionScore(10, 5, DRAWDOWN_LIMIT + 1)
        r = run(rows)
        self.assertEqual(r["status"], "SYNTHETIC_REJECTED")
        self.assertTrue(r["strictly_positive_all_paired_gates"])
        self.assertFalse(r["drawdown_gate"])

    def test_missing_disordered_and_unqualified_days_are_inconclusive(self):
        rows = grid()
        for r in (
            run(rows[:-1]),
            run(rows[::-1]),
            run(rows[:-1] + [replace(rows[-1], qualified=False)]),
            run(rows, assumptions_allow_inference=False),
        ):
            self.assertTrue(r["status"].startswith("INCONCLUSIVE_"))
            self.assertNotIn("bootstrap_lower_day_sum_units", r)
        with self.assertRaisesRegex(ValueError, "SYNTHETIC_ONLY"):
            run(rows, source_kind="ARCHIVE_REPLAY")

    def test_rank_is_125th_one_based_without_interpolation(self):
        rows = grid()
        rows[0].scores["BTC-USD", "ADVERSE"] = SessionScore(0, 0, 0)
        for low_count, expected in ((124, 300), (125, 0)):
            draws = np.ones((20_000, 30), dtype=np.int64)
            draws[:low_count] = 0
            with (
                self.subTest(low_count=low_count),
                patch(
                    "f6_synthetic_paired_gate.stationary_indices", return_value=draws,
                ),
            ):
                r = run(rows)
            bounds = r["bootstrap_lower_day_sum_units"]["5"]
            self.assertEqual(bounds["BTC-USD/ADVERSE/vs_CASH"], expected)
            self.assertEqual(bounds["ETH-USD/ADVERSE/vs_CASH"], 300)
            self.assertEqual(r["strictly_positive_all_paired_gates"], expected > 0)
