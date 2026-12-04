"""Non-order, loopback-only publication/observation timing bracket."""

from __future__ import annotations

import time
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from independent_soak_replay import strict_json
from p0f3_http_sse import MAX_FRAME, digest, frame, verify_http_version
from v36_live_engine import PRODUCTS, LiveMarketEngine

MAX_OBSERVED_VERSIONS = 256


def require(ok, reason):
    if not ok:
        raise ValueError("LOCAL_AVAILABILITY_" + reason)


class OfflinePublicationClock(LiveMarketEngine):
    """Add a bounded observational clock without altering state or wire schemas."""

    def __init__(self):
        super().__init__(mode="ARCHIVE_SIMULATION")
        self._publication_marks = {}

    def consume(self, envelope_line):
        # The engine takes the same reentrant lock: it may notify waiters,
        # but none can read appended rows until the outer lock is released.
        with self._cv:
            before = self.version
            super().consume(envelope_line)
            if before == self.version:
                return
            rows = [
                row
                for p in PRODUCTS
                for row in reversed(self.rows[p])
                if row["state_version"] > before
            ]
            bounded = (
                self.status == "HEALTHY"
                and len(rows) == self.version - before
                and len(self._publication_marks) + len(rows) <= MAX_OBSERVED_VERSIONS
            )
            if not bounded:
                self.transport_lost("OFFLINE_AVAILABILITY_MARK_BOUND")
                require(False, "MARK_BOUND")
            marked = time.monotonic_ns()
            for row in rows:
                key = (row["session_id"], row["product"], row["state_version"])
                self._publication_marks[key] = (marked, digest(row))

    def bracket(self, row, *, sse_complete_ns, http_start_ns, http_complete_ns):
        key = (row["session_id"], row["product"], row["state_version"])
        with self._cv:
            self._stale_if_necessary()
            require(
                self.status == "HEALTHY"
                and row["session_id"] == self.session_id
                and row["mode"] == "ARCHIVE_SIMULATION"
                and row["live_feed"] is False
                and row["trading_enabled"] is False
                and row["execution_authorized"] is False,
                "SESSION",
            )
            proof = self._publication_marks.get(key)
            require(proof is not None and proof[1] == digest(row), "EXACT_ROW")
        lower = proof[0]
        require(
            0 < lower <= sse_complete_ns <= http_start_ns <= http_complete_ns,
            "CLOCK_ORDER",
        )
        return {
            "schema": "p0f4_loopback_observation_bracket_v1",
            "source_kind": "ARCHIVE_SIMULATION",
            "product": row["product"],
            "sse_observation_upper_from_lock_marker_ns": sse_complete_ns - lower,
            "http_observation_upper_from_lock_marker_ns": http_complete_ns - lower,
            "http_request_to_verified_body_ns": http_complete_ns - http_start_ns,
            "shared_host_monotonic_clock": True,
            "actual_feature_compute_availability_verified": False,
            "external_receiver_clock_calibrated": False,
            "oos_approved": False,
            "orders_enabled": False,
        }


def probe(port, engine, product):
    """Visit only the existing loopback gateway; match exact session and state."""
    require(type(port) is int and 0 < port <= 65535 and product in PRODUCTS, "TARGET")
    require(type(engine) is OfflinePublicationClock, "ENGINE")
    base = f"http://127.0.0.1:{port}/api/v36/"
    opener = build_opener(ProxyHandler({}))
    with opener.open(
        base + "stream?" + urlencode({"product": product}), timeout=3
    ) as s:
        require(
            s.status == 200 and s.headers.get_content_type() == "text/event-stream",
            "HANDSHAKE",
        )
        kind, cursor, hello, _ = frame(s)
        require(
            kind == "source"
            and cursor is None
            and hello["mode"] == "ARCHIVE_SIMULATION"
            and hello["product"] == product
            and hello["trading_enabled"] is False
            and hello["execution_authorized"] is False,
            "HANDSHAKE",
        )
        kind, cursor, row, _ = frame(s)
        require(
            kind == "snapshot"
            and row["product"] == product
            and row["session_id"] == hello["session_id"]
            and cursor
            == "v36:{}:{}:{}".format(row["session_id"], product, row["state_version"]),
            "CURSOR",
        )
        sse_parsed = time.monotonic_ns()
        uri = (
            base
            + "state?"
            + urlencode(
                {
                    "session": row["session_id"],
                    "product": product,
                    "version": row["state_version"],
                }
            )
        )
        http_start = time.monotonic_ns()
        with opener.open(uri, timeout=3) as r:
            raw = r.read(MAX_FRAME + 1)
            require(0 < len(raw) <= MAX_FRAME, "HTTP_BOUND")
            verify_http_version(
                r.status, strict_json(raw), row, product, row["session_id"]
            )
        http_complete = time.monotonic_ns()
    return engine.bracket(
        row,
        sse_complete_ns=sse_parsed,
        http_start_ns=http_start,
        http_complete_ns=http_complete,
    )
