"""Post-capture qualifier for the exact 1800s supervised scope. No launch."""

from __future__ import annotations

from independent_soak_replay import parse_utc, strict_json
from p0e4_quarantine_audit import MAX_MANIFEST, pinned, verify_supervised_30m
from p0f2_live_observer import compare
from p0f4_offline_policy import DURATION, NS, exact_int, need
from p0f_public_180s import coverage


def reconcile_native_times(covered, producer):
    # Both sets of bounds use the same parent/receiver interval, so offset
    # uncertainty cancels when subtracting equally sided endpoints.
    need(
        covered["offset_uncertainty_ns"] == producer["offset_uncertainty_ns"]
        and 0 <= producer["ready_lower_ns"] - covered["ready_lower_ns"] <= 4 * NS
        and 0 <= producer["last_lower_ns"] - covered["last_lower_ns"] <= 5 * NS,
        "SUPERVISED_SEAL_CLOCK",
    )


def require_live_sample_span(observed):
    exact_int(
        observed["checked_state_span_ns"],
        (DURATION - 25) * NS,
        (DURATION + 25) * NS,
        "SUPERVISED_TAP_SPAN",
    )
    exact_int(
        observed["checked_state_samples"],
        (DURATION * 85 + 99) // 100,
        12_000,
        "SUPERVISED_TAP_SAMPLES",
    )


def assess_supervised_30m(root, pin, *, supervisor, observed):
    """Match one quarantined capture to its monitored TAP, clocks and three replays."""
    need(
        supervisor["process"]["session_empty_after_wait"] is True,
        "SUPERVISED_REAP",
    )
    require_live_sample_span(observed)
    witness = verify_supervised_30m(root, pin)
    path = root / "manifest.json"
    raw = pinned(path, MAX_MANIFEST, pin)
    manifest = strict_json(raw)
    need(
        (
            parse_utc(manifest["finished_at_utc"])
            - parse_utc(manifest["capture_window_start_ready_utc"])
        ).total_seconds()
        <= DURATION + 25,
        "SUPERVISED_WALL_WINDOW",
    )
    data = coverage(root, manifest, DURATION, fixture_clock=supervisor["clock"])
    native = data.pop("fixture_time_and_bytes")
    reconcile_native_times(native, supervisor["producer_clock"])
    need(
        native["sealed_wire_bytes"] == manifest["bytes"]
        and native["sealed_archive_line_bytes"] == observed["bytes"]
        and native["sealed_messages"] == observed["messages"]
        and all(v > 0 for v in data["trade_records_after_ready"].values()),
        "SUPERVISED_TOTAL_PARITY",
    )
    match = compare(root, pin, {"witness": witness}, observed, fixture=False)
    need(pinned(path, MAX_MANIFEST, pin) == raw, "SUPERVISED_MANIFEST_CHANGED")
    return {
        "schema": "p0f4_supervised_capture_witness_v1",
        "witness": witness,
        "coverage": data | {"native_time_and_bytes": native},
        "observer": match,
        "http_sse_parity_verified": False,
        "operational_capture_verified": False,
        "research_admitted": False,
        "five_hour_approved": False,
        "orders_enabled": False,
    }
