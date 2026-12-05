"""Existing depth and accounting, with an isolated two-arm synthetic fixture."""

from __future__ import annotations

from datetime import UTC, date, datetime
from functools import partial

from f6_liquidity_recovery import POLICY
from f6_timing_placebo import (
    ENTRY_STOP_SECONDS,
    EPOCH_SECONDS,
    PRODUCTS,
    VERSION,
    FrozenDensity,
    should_trigger,
)
from h5_experiment_registry import sha
from u2b_model_evidence import PRE_PACKET_LEFT_CLOSED
from u2d_f7_execution_evidence import MAX_PACKETS, execute

SCENARIOS = {
    "BASE": {},
    "ADVERSE": {
        "fee_bps": "20",
        "extra_slippage_bps": "4",
        "latency_ms": 250,
    },
}
ARMS = ("F6", "TIMING_PLACEBO")


def require(ok, code):
    if not ok:
        raise ValueError("F6_SYNTHETIC_PAIR_" + code)


def window_start(day):
    return (
        int(datetime(day.year, day.month, day.day, 15, tzinfo=UTC).timestamp()) * 1000
    )


def select(decision, signal, *, arm, start, product, day, density):
    delta = decision - start
    require(delta >= 0 and delta % 1000 == 0, "DECISION_CLOCK")
    index = delta // 1000
    if index >= EPOCH_SECONDS - ENTRY_STOP_SECONDS:
        return False
    if arm == "F6":
        return signal
    return should_trigger(product, day, index, density=density, eligible=True)


def run_fixture(packets, *, source_kind, day, product, density, score=False):
    require(source_kind == "SYNTHETIC_TEST_ONLY", "SOURCE")
    require(
        type(day) is date and product in PRODUCTS and type(density) is FrozenDensity,
        "SCOPE",
    )
    require(type(packets) is tuple and 0 < len(packets) <= MAX_PACKETS, "PACKET_BOUND")
    start = window_start(day)
    end = start + 1000 * EPOCH_SECONDS
    require(packets[0][1] == start and packets[-1][1] == end, "SESSION_COVERAGE")
    scope = {
        "utc_day": day.isoformat(),
        "product": product,
        "placebo_version": VERSION,
        "calibration": [density.actionable_signals, density.eligible_decisions],
        "starting_cash_per_arm_quote": POLICY["initial_cash"],
        "entry_stop_seconds": ENTRY_STOP_SECONDS,
        "cost_scenarios": SCENARIOS,
    }
    results = {}
    packet_hashes, grids = set(), set()
    for name, overrides in SCENARIOS.items():
        results[name] = group = {}
        policy = POLICY | overrides
        for arm in ARMS:
            rule = partial(
                select,
                arm=arm,
                start=start,
                product=product,
                day=scope["utc_day"],
                density=density,
            )
            try:
                evidence = execute(
                    lambda: iter(packets),
                    product,
                    policy,
                    return_clock=PRE_PACKET_LEFT_CLOSED,
                    entry_rule=rule,
                    session_score=score,
                )
            except ValueError as exc:
                if str(exc) not in ("U2D_FINAL_GRID_NOT_FLAT", "U2D_MISSING_HELD_MARK"):
                    raise
                group[arm] = {"status": "INCONCLUSIVE_UNRESOLVED_OR_UNMARKED"}
                continue
            bars = evidence["bars"]
            grid = tuple(bars["timestamps"])
            require(
                bars["grid_start_ms"] == start
                and bars["grid_end_ms"] == end
                and len(grid) == EPOCH_SECONDS
                and evidence["f7_accounting_parity"],
                "EXECUTION_COVERAGE",
            )
            if score and bars["session_score"]["fresh_grid_decisions"] != EPOCH_SECONDS:
                group[arm] = {"status": "INCONCLUSIVE_STALE_OR_MISSING_GRID"}
                continue
            grids.add(grid)
            packet_hashes.add(evidence["canonical_packet_stream_sha256"])
            group[arm] = {
                "status": "MODELED_ROUNDTRIPS" if bars["fills"] else "NO_TRADE",
                "fills": bars["fills"],
                "final_cash_quote": bars["final_cash"],
                "trade_costs_quote": bars["total_quote_costs"],
                "independent_f7_accounting_verified": True,
            }
            if score:
                group[arm]["session_score"] = bars["session_score"]
    require(len(packet_hashes) <= 1 and len(grids) <= 1, "ARM_PARITY")
    complete = all(
        arm["status"] in ("MODELED_ROUNDTRIPS", "NO_TRADE")
        for scenario in results.values()
        for arm in scenario.values()
    )
    return {
        "schema": "f6_synthetic_pair_depth_replay_v1",
        "status": "SYNTHETIC_PAIR_OK" if complete else "SYNTHETIC_PAIR_INCONCLUSIVE",
        "scope_sha256": sha(scope),
        **({"packet_stream_sha256": next(iter(packet_hashes), None)} if score else {}),
        "same_synthetic_source_and_grid_for_completed_arms": bool(packet_hashes),
        "cash_control_assumes_no_positions": True,
        "arms_use_separate_simulated_capital": True,
        "scenarios": results,
        "real_study_scored": False,
        "risk_qualification_completed": False,
        "alpha_confirmed": False,
        "orders_enabled": False,
    }
