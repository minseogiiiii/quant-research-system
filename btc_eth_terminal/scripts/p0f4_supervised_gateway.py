"""Read-only, readiness-anchored TCP parity witness for the supervised 30m path."""

from __future__ import annotations

from dataclasses import dataclass

from p0f4_offline_policy import NS, PRODUCTS, need
from p0f4_segment_ledger import EDGE_SLOP_NS, verify_segment_prefix, verify_segments
from p0f4_segmented_fixture import SegmentedGateway
from p0f4_window_lease import LeaseLedger, leases


@dataclass(frozen=True)
class SupervisedSchedule:
    ready_ns: int
    session: str

    def check_health(self, health):
        need(
            health["mode"] == "LIVE_SOURCE"
            and health["status"] == "HEALTHY"
            and health["live_feed"] is True
            and health["session_id"] == self.session
            and type(health["connection_gaps"]) is int
            and health["connection_gaps"] == 0
            and set(health["snapshots"]) == PRODUCTS
            and health["execution_authorized"] is False
            and health["trading_enabled"] is False,
            "SUPERVISED_WINDOW_HEALTH",
        )

    def slot(self, index):
        plan = leases(self.ready_ns)[index]
        return plan.opens_ns, plan.opens_ns + plan.duration_ns, plan.drain_until_ns

    def reconcile_archive_ready(self, archive_clock):
        need(
            archive_clock["ready_lower_ns"]
            <= self.ready_ns
            <= archive_clock["ready_upper_ns"] + 4 * NS
            and leases(self.ready_ns)[-1].drain_until_ns
            <= archive_clock["last_lower_ns"],
            "SUPERVISED_WINDOW_CLOCK",
        )


class SupervisedGateway(SegmentedGateway):
    """Shares the exact HTTP/SSE/independent publisher proof for both products."""

    def __init__(self):
        super().__init__(fixture=False)

    @property
    def open_slop_ns(self):
        return EDGE_SLOP_NS

    def duration_ns(self, index):
        return leases(self.schedule.ready_ns)[index].duration_ns

    def make_schedule(self, health, now_ns):
        session = health["session_id"]
        schedule = SupervisedSchedule(now_ns, session)
        schedule.check_health(health)
        return schedule, LeaseLedger(now_ns, session)

    def relative_windows(self, windows):
        rel = []
        for window in windows:
            need(
                window["session_before"] == self.schedule.session,
                "SUPERVISED_WINDOW_SESSION",
            )
            rel.append(
                window
                | {
                    k: window[k] - self.schedule.ready_ns
                    for k in ("opened_ns", "closed_ns", "drained_ns")
                }
            )
        return rel

    def verify_progress(self, window):
        return verify_segment_prefix(self.relative_windows([*self.windows, window]))

    def verify_windows(self):
        return verify_segments(self.relative_windows(self.windows))

    def timing_receipt(self):
        report = self.lease_ledger.seal()
        return {
            "production_window_lease_verified": True,
            "bounded_gateway_lease": report,
            "market_capture_authorized": False,
        }
