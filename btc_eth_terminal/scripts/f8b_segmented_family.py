"""Whole-epoch diagnostics on a pinned H6 family, never a regular return grid."""
from __future__ import annotations

import math
from pathlib import Path
from statistics import mean, median

from f6_liquidity_recovery import POLICY
from h5_experiment_registry import sha
from h6_registered_strategy_runner import FAMILY, prepare, run
from h8_qualification import assess
from u2_h5_registry_view import RegistryView

MIN_DURATION_MS = 30 * 86400000


def need(ok, reason):
    if not ok:
        raise ValueError("F8B_" + reason)


def analyze(report, journal, plan_pin, head, report_pin):
    """Use the unchanged H8 verdict, then descriptive paired session statistics."""
    view = RegistryView(Path(journal), plan_pin, head)
    before = view.read()
    qualification = assess(report, journal, plan_pin, head, report_pin)
    need(view.read() == before, "JOURNAL_CHANGED")
    plan = report["plan"]
    cat = report["catalog"]
    need(
        plan["family"] == FAMILY and cat["cross_epoch_continuity"] is False
        and cat["nonoverlapping_source_intervals"] is True,
        "FAMILY_OR_CATALOG",
    )
    sessions = cat["sessions"]
    need(
        len(sessions) == cat["session_count"]
        and len({s["source_manifest_sha256"] for s in sessions}) == len(sessions)
        and all(
            type(s["first_receiver_ms"]) is int
            and type(s["last_receiver_ms"]) is int
            and 0 < s["first_receiver_ms"] < s["last_receiver_ms"] < 2**53
            and s["role"] == "DEVELOPMENT"
            for s in sessions
        ),
        "SESSION_INVENTORY",
    )
    gaps = [
        b["first_receiver_ms"] - a["last_receiver_ms"]
        for a, b in zip(sessions[:-1], sessions[1:], strict=True)
    ]
    need(all(g > 0 for g in gaps), "SESSION_OVERLAP")
    observed_span = sum(
        s["last_receiver_ms"] - s["first_receiver_ms"] for s in sessions
    )
    wall_span = sessions[-1]["last_receiver_ms"] - sessions[0]["first_receiver_ms"]
    need(observed_span + sum(gaps) == wall_span, "COVERAGE_IDENTITY")
    products = {t["parameters"]["product"] for t in plan["trials"]}
    need(len(products) == 1, "MIXED_PRODUCT")
    baseline_ids = [
        t["trial_id"] for t in plan["trials"]
        if t["parameters"]["hold_ms"] == POLICY["hold_ms"]
    ]
    need(len(baseline_ids) <= 1, "BASELINE_INVENTORY")
    baseline = baseline_ids[0] if baseline_ids else None
    results = report["results"]
    complete = before["all_complete"]
    paired = complete and baseline is not None
    baseline_values = (
        [s["net_return"] for s in next(
            r for r in results if r["trial_id"] == baseline
        )["sessions"]]
        if paired else None
    )
    rows = []
    for original, q in zip(results, qualification["trials"], strict=True):
        row = {
            "trial_id": q["trial_id"],
            "parameters": q["parameters"],
            "status": q["trial_status"],
            "qualification": q["verdict"],
            "failure_reason": original.get("reason"),
            "observed_sessions": len(original["sessions"]),
            "paired_session_deltas": None,
            "equal_session_mean_net_return": None,
            "median_session_net_return": None,
            "positive_sessions": None,
            "active_sessions": None,
        }
        if original["status"] == "COMPLETE":
            values = [s["net_return"] for s in original["sessions"]]
            need(all(math.isfinite(x) for x in values), "RETURN_DOMAIN")
            row.update(
                equal_session_mean_net_return=mean(values),
                median_session_net_return=median(values),
                positive_sessions=sum(x > 0 for x in values),
                active_sessions=sum(s["closed_roundtrips"] > 0
                                    for s in original["sessions"]),
            )
            if paired:
                row["paired_session_deltas"] = [
                    {"source_manifest_sha256": s["source_manifest_sha256"],
                     "delta_net_return": a - b}
                    for s, a, b in zip(sessions, values, baseline_values, strict=True)
                ]
        rows.append(row)
    return {
        "schema": "f8b_segmented_family_diagnostic_v1",
        "source_kind": plan["source_kind"],
        "plan_sha256": plan_pin,
        "registry_head_sha256": head,
        "development_report_sha256": report_pin,
        "catalog_sha256": cat["catalog_sha256"],
        "session_count": len(sessions),
        "sum_session_receiver_span_ms": observed_span,
        "wall_span_ms": wall_span,
        "between_session_gap_ms": sum(gaps),
        "receiver_span_is_not_verified_market_coverage": True,
        "trial_count": len(rows),
        "all_complete": complete,
        "baseline_trial_id": baseline,
        "paired_status": (
            "DESCRIPTIVE_ONLY" if paired else
            "INCOMPLETE_TRIAL_FAMILY" if not complete else "BASELINE_NOT_REGISTERED"
        ),
        "trials": rows,
        "capital_reset_per_session": True,
        "equity_stitched": False,
        "continuous_regular_grid_available": False,
        "minimum_continuous_duration_ms": MIN_DURATION_MS,
        "dsr": None,
        "pbo": None,
        "annualized_sharpe": None,
        "bootstrap": None,
        "statistical_significance_verified": False,
        "all_prior_research_trials_verified": False,
        "holdout_read": False,
        "selection_performed": False,
        "actual_fills_verified": False,
        "research_admitted": False,
        "oos_approved": False,
        "executable_alpha_verified": False,
        "orders_enabled": False,
    }


def run_study(
    entries, trials, embargo_ms, seed, journal, expected_plan, *, fixture=False
):
    """Re-use H6 execution only after its entire proposed plan matches a prior pin."""
    plan, _ = prepare(entries, embargo_ms, trials, seed, fixture=fixture)
    need(sha(plan) == expected_plan, "PREEXECUTION_PLAN_PIN")
    journal = Path(journal)
    need(journal.is_absolute() and not journal.exists(), "NEW_JOURNAL")
    report = run(
        entries, embargo_ms, trials, seed, journal, fixture=fixture,
        expected_plan_sha256=expected_plan,
    )
    need(report["plan_sha256"] == expected_plan, "EXECUTION_PLAN_CHANGED")
    report_pin = sha(report)
    summary = analyze(
        report, journal, expected_plan, report["registry_head_sha256"], report_pin
    )
    return {"development_report": report, "diagnostic": summary}
