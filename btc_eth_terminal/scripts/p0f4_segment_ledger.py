"""Audit logical Q18-style segment receipts. No network or live approval."""

from __future__ import annotations

import re

from p0f3_http_sse import MAX_ROWS, MAX_STREAM_BYTES
from p0f4_offline_policy import DURATION, NS, PRODUCTS, WINDOW_SLOTS, exact_int, need

HASH = re.compile(r"[0-9a-f]{64}")
SESSION = re.compile(r"[0-9a-f]{32}")
EDGE_SLOP_NS = 2 * NS


def checked_rows(rows):
    need(
        isinstance(rows, (list, tuple)) and 2 <= len(rows) <= MAX_ROWS,
        "SEGMENT_ROWS_BOUND",
    )
    last = 0
    for row in rows:
        need(isinstance(row, (list, tuple)) and len(row) == 2, "SEGMENT_ROW_SCHEMA")
        version, digest = row
        exact_int(version, last + 1, 2**63 - 1, "SEGMENT_VERSION_ORDER")
        need(isinstance(digest, str) and HASH.fullmatch(digest), "SEGMENT_HASH")
        last = version
    return tuple(map(tuple, rows))


def verify_segments(windows, *, fixture_schedule=None):
    need(
        isinstance(windows, (list, tuple)) and len(windows) == len(WINDOW_SLOTS),
        "SEGMENT_COUNT",
    )
    matched = verify_segment_prefix(windows, fixture_schedule=fixture_schedule)
    return {
        "offline_segment_ledger_pass": True,
        "windows": len(windows),
        "planned_observation_seconds": (
            sum(duration for _, duration in WINDOW_SLOTS)
            if fixture_schedule is None
            else None
        ),
        "fixture_wall_clock_verified": fixture_schedule is not None,
        "matched_receipts": matched,
        "continuous_sse_verified": False,
        "live_30m_approved": False,
        "orders_enabled": False,
    }


def verify_segment_prefix(windows, *, fixture_schedule=None):
    """Check only completed windows; return counts, never a qualification."""
    need(
        isinstance(windows, (list, tuple)) and 1 <= len(windows) <= len(WINDOW_SLOTS),
        "SEGMENT_COUNT",
    )
    last = {}
    session = None
    matched = dict.fromkeys(sorted(PRODUCTS), 0)
    scheduled_windows = zip(WINDOW_SLOTS[:len(windows)], windows, strict=True)
    for i, ((offset, duration), window) in enumerate(scheduled_windows):
        observed_session = window["session_before"]
        need(
            isinstance(observed_session, str)
            and SESSION.fullmatch(observed_session)
            and observed_session == window["session_after"]
            and (session is None or observed_session == session),
            "SEGMENT_SOURCE_SESSION",
        )
        session = observed_session
        need(
            window["source_healthy_before"] is True
            and window["source_healthy_after"] is True
            and window["orders_enabled"] is False,
            "SEGMENT_SOURCE_HEALTH",
        )
        exact_int(window["index"], i, i, "SEGMENT_ORDER")
        if fixture_schedule is not None:
            need(
                observed_session == fixture_schedule.session, "SEGMENT_FIXTURE_SESSION"
            )
            fixture_schedule.check_window(
                i,
                opened=window["opened_ns"],
                closed=window["closed_ns"],
                drained=window["drained_ns"],
            )
        else:
            opened = exact_int(
                window["opened_ns"],
                offset * NS,
                offset * NS + EDGE_SLOP_NS,
                "SEGMENT_OPEN",
            )
            closed = exact_int(
                window["closed_ns"],
                opened + duration * NS,
                opened + duration * NS + EDGE_SLOP_NS,
                "SEGMENT_CLOSE",
            )
            # The scheduled end of each cooldown must precede the next slot.
            drain_bound = (
                WINDOW_SLOTS[i + 1][0] if i + 1 < len(WINDOW_SLOTS) else DURATION
            )
            exact_int(
                window["drained_ns"], closed, drain_bound * NS, "SEGMENT_DRAIN_TIME"
            )
        exact_int(window["active_streams_after"], 0, 0, "SEGMENT_STREAM_LEAK")
        need(set(window["products"]) == PRODUCTS, "SEGMENT_PRODUCT_SET")
        seen_global_versions = set()
        for product in sorted(PRODUCTS):
            row = window["products"][product]
            exact_int(row["sse_bytes"], 1, MAX_STREAM_BYTES, "SEGMENT_BYTE_CAP")
            published = checked_rows(row["published"])
            stream = checked_rows(row["sse"])
            http = checked_rows(row["http"])
            # Anchors must be captured independently by the publisher, not
            # inferred from the first and last client response.
            exact_int(
                row["open_version"],
                published[0][0],
                published[0][0],
                "SEGMENT_OPEN_ANCHOR",
            )
            exact_int(
                row["close_version"],
                published[-1][0],
                published[-1][0],
                "SEGMENT_CLOSE_ANCHOR",
            )
            need(published == stream == http, "SEGMENT_EXACT_PARITY")
            versions = {v for v, _ in published}
            need(not versions & seen_global_versions, "SEGMENT_PRODUCT_COLLISION")
            seen_global_versions.update(versions)
            if product in last:
                v, h = published[0]
                previous_v, previous_h = last[product]
                need(
                    v > previous_v or (v == previous_v and h == previous_h),
                    "SEGMENT_RECONNECT_REGRESSION",
                )
            last[product] = published[-1]
            matched[product] += len(published)
    return matched
