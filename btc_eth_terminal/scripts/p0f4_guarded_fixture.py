"""Compose existing collector, TAP, gateway and capacity gates offline only."""

from __future__ import annotations

import os
import re
import stat

from independent_soak_replay import strict_json
from p0f2_live_observer import TapWitness, compare
from p0f2_live_observer import need as tap_need
from p0f3_http_sse import GatewayWitness
from p0f4_clock_bridge import verify_span
from p0f4_offline_policy import DURATION, NS, need
from p0f_public_180s import assess, capture


class GuardedTap(TapWitness):
    def __init__(self, *, transport=None, fixture=True):
        super().__init__(fixture=fixture, transport=transport)
        self.producer_clock = None

    def prepare(self, work):
        self.work = work
        return super().prepare(work)

    def on_eof(self, count, total):
        try:
            fd = os.open(
                self.work / ".p0f4-producer-seal",
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            )
        except FileNotFoundError:
            tap_need(False, "F4_EARLY_EOF")
        with os.fdopen(fd, "rb") as f:
            tap_need(stat.S_ISREG(os.fstat(f.fileno()).st_mode), "F4_SEAL_FILE")
            raw = f.read(257)
        tap_need(0 < len(raw) <= 256, "F4_SEAL_SIZE")
        data = strict_json(raw)
        tap_need(
            type(data) is dict
            and set(data)
            == {"ready_ns", "sealed_ns", "duration", "messages", "line_bytes"}
            and all(
                type(data[k]) is int for k in ("duration", "messages", "line_bytes")
            )
            and data["duration"] in ((15, 35) if self.fixture else (DURATION,))
            and data["messages"] == count > 0
            and data["line_bytes"] == total > 0
            and all(
                isinstance(data[k], str) and re.fullmatch(r"[1-9][0-9]{0,18}", data[k])
                for k in ("ready_ns", "sealed_ns")
            ),
            "F4_SEAL_FIELDS",
        )
        ready, sealed = int(data["ready_ns"]), int(data["sealed_ns"])
        duration = data["duration"]
        tap_need(
            duration * NS <= sealed - ready <= (duration + 25) * NS, "F4_SEAL_DURATION"
        )
        self.producer_clock = {
            "ready_ns": ready,
            "sealed_ns": sealed,
            "duration": duration,
        }

    def verify_producer_clock(self, clock, duration):
        seal = self.producer_clock
        need(seal is not None and seal["duration"] == duration, "PRODUCER_SEAL_MISSING")
        return verify_span(clock, seal["ready_ns"], seal["sealed_ns"])

    def checkpoint(self):
        """Called while the child is running so a rejected TAP halts capture."""
        failure = self.failure
        tap_need(failure is None, failure or "GUARDED_TAP")


def run_guarded_fixture(work):
    """Read-only qualification of one real 15s fixture, not segmented run approval."""
    with GatewayWitness(fixture=True) as gateway, GuardedTap(transport=gateway) as tap:
        root, pin, process = capture(
            work,
            fixture=True,
            observer=tap,
            f4_fixture_guard=True,
        )
        transport = gateway.finish()
        source = assess(
            root,
            pin,
            fixture=True,
            duration=15,
            fixture_clock=process["fixture_clock"],
        )
        archive = compare(root, pin, source, tap.result, fixture=True)

    checked = source["coverage"]["fixture_time_and_bytes"]
    need(
        checked["sealed_archive_line_bytes"] == archive["tap"]["bytes"]
        and checked["sealed_messages"] == archive["tap"]["messages"]
        and process["fixture_process_witness"]["session_empty_after_wait"],
        "GUARDED_COMPOSITION_PARITY",
    )
    return {
        "source": source,
        "archive": archive,
        "transport": transport,
        "process": process,
        "fixture_guarded_parity": True,
        "seven_windows_verified": False,
        "live_30m_approved": False,
        "five_hour_approved": False,
        "research_admitted": False,
        "orders_enabled": False,
    }
