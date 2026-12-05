"""Synthetic-only paired inference mechanics for the prospective F6 draft."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
from stationary_index_paths import stationary_indices
from u2c_result_evidence import SCALE

DAYS, DRAWS = 30, 20_000
SEED, MEAN_BLOCKS = 20261204, (3, 5, 7)
RANK = (DRAWS + 159) // 160  # one-sided 0.05 / 8, first rank is 1
DRAWDOWN_LIMIT = SCALE // 50
CELLS = tuple(
    (product, scenario)
    for product in ("BTC-USD", "ETH-USD")
    for scenario in ("BASE", "ADVERSE")
)
CONTRASTS = tuple(
    f"{product}/{scenario}/vs_{peer}"
    for product, scenario in CELLS
    for peer in ("CASH", "PLACEBO")
)


@dataclass(frozen=True)
class SessionScore:
    candidate_net_units: int
    placebo_net_units: int
    candidate_drawdown_units: int


@dataclass(frozen=True)
class Day:
    utc_date: date
    qualified: bool
    scores: dict


def require(ok, why):
    if not ok:
        raise ValueError("F6_SYNTHETIC_PAIRED_" + why)


def evaluate(days, *, frozen_start, source_kind, assumptions_allow_inference):
    require(source_kind == "SYNTHETIC_TEST_ONLY", "SYNTHETIC_ONLY")
    require(
        type(frozen_start) is date
        and frozen_start <= date.max - timedelta(days=DAYS)
        and type(days) in (list, tuple)
        and len(days) <= DAYS
        and type(assumptions_allow_inference) is bool,
        "CALENDAR_INPUT",
    )
    base = {
        "schema": "f6_synthetic_paired_mechanics_v1",
        "synthetic_only": True,
        "external_provenance_verified": False,
        "oos_approved": False,
        "alpha_confirmed": False,
        "execution_authorized": False,
    }
    if not assumptions_allow_inference:
        return base | {"status": "INCONCLUSIVE_ASSUMPTIONS"}
    if len(days) != DAYS:
        return base | {"status": "INCONCLUSIVE_MISSING_DAYS"}
    matrix, max_dd = [], 0
    for i, day in enumerate(days):
        require(
            type(day) is Day
            and type(day.utc_date) is date
            and type(day.qualified) is bool
            and type(day.scores) is dict,
            "DAY_SCHEMA",
        )
        if day.utc_date != frozen_start + timedelta(days=i) or not day.qualified:
            return base | {"status": "INCONCLUSIVE_CALENDAR_OR_QUALIFICATION"}
        require(set(day.scores) == set(CELLS), "SCENARIO_COVERAGE")
        contrasts = []
        for k in CELLS:
            r = day.scores[k]
            require(
                type(r) is SessionScore
                and type(r.candidate_net_units) is int
                and -SCALE <= r.candidate_net_units <= SCALE
                and type(r.placebo_net_units) is int
                and -SCALE <= r.placebo_net_units <= SCALE
                and type(r.candidate_drawdown_units) is int
                and 0 <= r.candidate_drawdown_units <= SCALE,
                "SESSION_SCORE",
            )
            contrasts += [
                r.candidate_net_units,
                r.candidate_net_units - r.placebo_net_units,
            ]
            max_dd = max(max_dd, r.candidate_drawdown_units)
        matrix.append(contrasts)
    series = np.asarray(matrix, dtype=np.int64)
    bounds = {}
    for block in MEAN_BLOCKS:
        seq = stationary_indices(DAYS, DRAWS, DAYS, SEED, block)
        # One matrix of resampled dates for all comparisons. Keeping scores in
        # fixed units preserves exact comparisons with zero and exact rank ties.
        sums = series[seq].sum(axis=1, dtype=np.int64)
        lower = np.partition(sums, RANK - 1, axis=0)[RANK - 1]
        bounds[str(block)] = dict(zip(CONTRASTS, (int(v) for v in lower), strict=True))
    means = dict(zip(CONTRASTS, (int(v) for v in series.sum(axis=0)), strict=True))
    paired = all(v > 0 for v in means.values()) and all(
        v > 0 for block in bounds.values() for v in block.values()
    )
    risk_ok = max_dd <= DRAWDOWN_LIMIT
    return base | {
        "status": "SYNTHETIC_MECHANICS_PASS"
        if paired and risk_ok
        else "SYNTHETIC_REJECTED",
        "strictly_positive_all_paired_gates": paired,
        "drawdown_gate": risk_ok,
        "worst_candidate_drawdown_units": max_dd,
        "raw_day_sum_units": means,
        "bootstrap_lower_day_sum_units": bounds,
        "mean_return_denominator": DAYS * SCALE,
        "bootstrap_rank": RANK,
        "bootstrap_draws": DRAWS,
        "seed": SEED,
    }
