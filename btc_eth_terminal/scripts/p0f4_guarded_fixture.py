"""Compose existing collector, TAP, gateway and capacity gates offline only."""

from __future__ import annotations

from p0f2_live_observer import TapWitness, compare
from p0f2_live_observer import need as tap_need
from p0f3_http_sse import GatewayWitness
from p0f4_offline_policy import need
from p0f_public_180s import assess, capture


class GuardedTap(TapWitness):
    def __init__(self, *, transport=None):
        super().__init__(fixture=True, transport=transport)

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
