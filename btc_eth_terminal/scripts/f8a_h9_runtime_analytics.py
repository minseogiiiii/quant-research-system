"""Offline cost-policy reruns and existing Fincept diagnostics on H9 evidence.

All scenarios remain visible. No selection, training, OOS or deployment claim.
"""
from __future__ import annotations

import math
from decimal import Decimal

from f6_fincept_metrics_adapter import PIN, evaluate
from h3_momentum_horizons import POLICY
from h5_experiment_registry import canonical, sha
from h5_fincept_robustness import bootstrap, modules
from independent_soak_replay import strict_json
from u2g_h9_portfolio_evidence import execute

MIN_DURATION_MS = 30 * 86400000
MAX_CASES = 3
BOOTSTRAP_SEED = 72
BOOTSTRAP_BLOCK = 12


def need(ok, reason):
    if not ok:
        raise ValueError("F8A_" + reason)


def cost_value(value, maximum):
    need(type(value) is str and 0 < len(value) <= 24, "COST_TYPE")
    x = Decimal(value)
    need(x.is_finite() and 0 <= x <= maximum, "COST_RANGE")
    need(x.as_tuple().exponent >= -18, "COST_PRECISION")
    return x


def scenario_metrics(row, initial_cash, *, fixture):
    base = {
        "horizon_ms": row["horizon_ms"],
        "cohort": row["cohort"],
        "status": row["status"],
        "reason": row["reason"],
        "trace_sha256": row["trace_sha256"],
        "metrics": None,
        "bootstrap": None,
        "bootstrap_status": "INELIGIBLE_ACCOUNTING",
    }
    if row["status"] != "ACCOUNTING_VERIFIED":
        need(row["bars"] is None, "INELIGIBLE_BARS")
        return base
    bars = row["bars"]
    values = bars["net_returns"]
    timestamps = bars["timestamps"]
    interval = bars["interval_ms"]
    metrics = evaluate(values, timestamps, interval)
    exact_return = float(Decimal(bars["final_cash"]) / initial_cash - 1)
    # Each bar is rounded to nearest 1e-12. With |r| <= .25, bound
    # relative product error by (1+0.5e-12/.7499999999995)^n - 1.
    relative_error = math.expm1(
        len(values) * math.log1p(0.5e-12 / .7499999999995)
    )
    tolerance = abs(1 + exact_return) * (relative_error + 1e-12)
    need(
        abs(metrics["total_return"] - exact_return) <= tolerance,
        "CASH_RETURN_PARITY",
    )
    if metrics["short_sample_warning"]:
        for k in (
            "annualized_sample_sharpe", "return_var_95", "return_cvar_95"
        ):
            metrics[k] = None
    base.update(
        metrics=metrics,
        net_cash_return=exact_return,
        total_quote_costs=bars["total_quote_costs"],
        grid_start_ms=bars["grid_start_ms"],
        grid_end_ms=bars["grid_end_ms"],
        observations=len(values),
        interval_ms=interval,
        bootstrap_status="INSUFFICIENT_DURATION",
    )
    duration = len(values) * interval
    if (fixture or duration >= MIN_DURATION_MS) and len(values) >= 200:
        if max(values) == min(values):
            base["bootstrap_status"] = "DEGENERATE_SERIES"
        else:
            _, _, mc = modules()
            base["bootstrap"] = bootstrap(
                values, mc, BOOTSTRAP_SEED, BOOTSTRAP_BLOCK
            )
            base["bootstrap_status"] = (
                "SYNTHETIC_DIAGNOSTIC_ONLY" if fixture
                else "DEVELOPMENT_DIAGNOSTIC_ONLY"
            )
    elif len(values) < 200:
        base["bootstrap_status"] = "INSUFFICIENT_OBSERVATIONS"
    return base


def run(factory, signals, policy=None, *, cost_cases=(), fixture=False, **kwargs):
    """Baseline and up to two explicit alternative cost policies.

    Cost reruns re-evaluate actual hypothetical fills, cash and risk. The
    supplied signals are frozen; no refit, no search or winner selection.
    """
    need(type(fixture) is bool, "FIXTURE_MODE")
    p = strict_json(canonical(POLICY if policy is None else policy))
    base_pair = (
        cost_value(p["fee_bps"], 100),
        cost_value(p["extra_slippage_bps"], 500),
    )
    need(
        type(cost_cases) in (list, tuple) and len(cost_cases) < MAX_CASES,
        "CASE_BOUND",
    )
    cases = [{
        "fee_bps": p["fee_bps"],
        "extra_slippage_bps": p["extra_slippage_bps"],
    }]
    pairs = {base_pair}
    for row in cost_cases:
        need(
            type(row) is dict and set(row) == set(cases[0]),
            "CASE_SCHEMA",
        )
        pair = (
            cost_value(row["fee_bps"], 100),
            cost_value(row["extra_slippage_bps"], 500),
        )
        need(pair not in pairs, "DUPLICATE_CASE")
        pairs.add(pair)
        cases.append(dict(row))
    initial = Decimal(kwargs.get("initial_cash", "10000"))
    need(initial.is_finite() and initial > 0, "INITIAL_CASH")
    signal_pin = sha(signals)
    case_pin = sha(cases)
    results = []
    source_pin = None
    inventory = None
    for case in cases:
        current = {**p, **case}
        evidence = execute(factory, signals, current, **kwargs)
        need(sha(signals) == signal_pin, "SIGNAL_MUTATION")
        source = evidence["canonical_packet_stream_sha256"]
        need(source_pin is None or source_pin == source, "CROSS_CASE_SOURCE")
        source_pin = source
        rows = [
            scenario_metrics(row, initial, fixture=fixture)
            for row in evidence["scenarios"]
        ]
        ids = [(r["horizon_ms"], r["cohort"]) for r in rows]
        need(inventory is None or inventory == ids, "SCENARIO_INVENTORY")
        inventory = ids
        results.append({
            "cost_policy": case,
            "policy_sha256": evidence["policy_sha256"],
            "execution_evidence_sha256": sha(evidence),
            "scenarios": rows,
        })
    # Differences compare the same cohort/horizon, never surviving winners.
    baseline = results[0]["scenarios"]
    for case in results:
        for a, b in zip(baseline, case["scenarios"], strict=True):
            comparable = (
                a["metrics"] is not None and b["metrics"] is not None
                and a["grid_start_ms"] == b["grid_start_ms"]
                and a["grid_end_ms"] == b["grid_end_ms"]
                and a["interval_ms"] == b["interval_ms"]
            )
            b["delta_net_cash_return_vs_baseline"] = (
                b["net_cash_return"] - a["net_cash_return"]
                if comparable else None
            )
    return {
        "schema": "f8a_h9_runtime_analytics_v1",
        "vendor_commit": PIN,
        "source_kind": "SYNTHETIC_TEST_ONLY" if fixture else "UNVERIFIED_INPUT",
        "source_sha256": source_pin,
        "signal_sha256": signal_pin,
        "cost_case_inventory_sha256": case_pin,
        "cases": results,
        "cost_path_scope": "FULL_H9_RERUN_FIXED_SIGNALS",
        "all_requested_scenarios_retained": True,
        "robustness_family_status": "BLOCKED_UNREGISTERED_TRIAL_MATRIX",
        "dsr": None,
        "pbo": None,
        "walk_forward": None,
        "all_prior_trials_verified": False,
        "actual_market_data_provenance_verified": False,
        "actual_fills_verified": False,
        "selection_performed": False,
        "research_admitted": False,
        "oos_approved": False,
        "executable_alpha_verified": False,
        "orders_enabled": False,
    }
