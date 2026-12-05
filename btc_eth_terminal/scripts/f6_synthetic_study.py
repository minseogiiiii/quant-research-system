"""Run the frozen paired test from generated packet streams, never receipts."""

from dataclasses import dataclass
from datetime import date, timedelta

from f6_synthetic_pair_replay import run_fixture
from f6_synthetic_paired_gate import DAYS, Day, SessionScore, evaluate
from f6_timing_placebo import PRODUCTS, FrozenDensity
from h5_experiment_registry import sha


@dataclass(frozen=True)
class FixtureDay:
    utc_date: date
    packets_by_product: dict


def need(condition, code):
    if not condition:
        raise ValueError("F6_SYNTHETIC_STUDY_" + code)


def run_study(
    days, *, frozen_start, source_kind, densities, assumptions_allow_inference
):
    args = dict(
        frozen_start=frozen_start,
        source_kind=source_kind,
        assumptions_allow_inference=assumptions_allow_inference,
    )
    # Reuse the exact gate's calendar, flag and source validation before replay.
    early = evaluate((), **args)
    if early["status"] == "INCONCLUSIVE_ASSUMPTIONS":
        return early
    need(type(days) is tuple and len(days) <= DAYS, "DAY_BOUND")
    if len(days) != DAYS:
        return early
    need(
        type(densities) is dict
        and set(densities) == set(PRODUCTS)
        and all(type(v) is FrozenDensity for v in densities.values()),
        "FROZEN_DENSITIES",
    )
    densities = densities.copy()
    for i, day in enumerate(days):
        need(type(day) is FixtureDay and type(day.utc_date) is date, "DAY_SCHEMA")
        if day.utc_date != frozen_start + timedelta(days=i):
            return early | {"status": "INCONCLUSIVE_CALENDAR_OR_QUALIFICATION"}
        need(
            type(day.packets_by_product) is dict
            and set(day.packets_by_product) == set(PRODUCTS),
            "PRODUCT_COVERAGE",
        )
    scores, source_pins = [], []
    for day in days:
        cells = {}
        for product in PRODUCTS:
            replay = run_fixture(
                day.packets_by_product[product],
                day=day.utc_date,
                product=product,
                density=densities[product],
                source_kind=source_kind,
                score=True,
            )
            if replay["status"] != "SYNTHETIC_PAIR_OK":
                return early | {
                    "status": "INCONCLUSIVE_CALENDAR_OR_QUALIFICATION",
                    "first_inconclusive_day": day.utc_date.isoformat(),
                    "first_inconclusive_product": product,
                }
            source_pins.append([replay["scope_sha256"], replay["packet_stream_sha256"]])
            for name, arms in replay["scenarios"].items():
                candidate = arms["F6"]["session_score"]
                placebo = arms["TIMING_PLACEBO"]["session_score"]
                cells[product, name] = SessionScore(
                    candidate["net_units"],
                    placebo["net_units"],
                    candidate["drawdown_units"],
                )
        scores.append(Day(day.utc_date, True, cells))
    return evaluate(tuple(scores), **args) | {
        "synthetic_session_source_sha256": sha(source_pins),
        "paired_days": len(scores),
    }
