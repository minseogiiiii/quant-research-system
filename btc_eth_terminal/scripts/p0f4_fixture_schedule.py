"""Readiness-anchored schedule for a short synthetic seven-window run."""

from __future__ import annotations

import re
from dataclasses import dataclass

from p0f4_offline_policy import NS, PRODUCTS, WINDOW_SLOTS, exact_int, need
from p0f_public_180s import F4_SEGMENTED_FIXTURE_DURATION

# Deliberately different from production's 240s/120s windows.
OFFSETS = tuple(2 + 4 * i for i, _ in enumerate(WINDOW_SLOTS))
WINDOW_SECONDS = 2
OPEN_SLOP_NS = NS // 2
ARCHIVE_READY_SLACK_NS = NS


@dataclass(frozen=True)
class FixtureSchedule:
    ready_observed_ns: int
    session: str

    @classmethod
    def from_health(cls, health, ready_observed_ns):
        exact_int(ready_observed_ns, 1, 2**63 - 1, "FIXTURE_OBSERVED_CLOCK")
        session = health["session_id"]
        need(
            isinstance(session, str) and re.fullmatch(r"[a-f0-9]{32}", session),
            "FIXTURE_SESSION",
        )
        schedule = cls(ready_observed_ns, session)
        schedule.check_health(health)
        return schedule

    def check_health(self, health):
        need(
            health["mode"] == "ARCHIVE_SIMULATION"
            and health["live_feed"] is False
            and health["status"] == "HEALTHY"
            and health["session_id"] == self.session
            and type(health["connection_gaps"]) is int
            and health["connection_gaps"] == 0
            and health["trading_enabled"] is False
            and health["execution_authorized"] is False
            and isinstance(health["snapshots"], list)
            and len(health["snapshots"]) == len(PRODUCTS)
            and set(health["snapshots"]) == PRODUCTS,
            "FIXTURE_READINESS",
        )

    def slot(self, index):
        exact_int(index, 0, len(OFFSETS) - 1, "FIXTURE_WINDOW_INDEX")
        start = self.ready_observed_ns + OFFSETS[index] * NS
        end = start + WINDOW_SECONDS * NS
        next_offset = (
            OFFSETS[index + 1]
            if index + 1 < len(OFFSETS)
            else F4_SEGMENTED_FIXTURE_DURATION - 2
        )
        return start, end, self.ready_observed_ns + next_offset * NS

    def check_window(self, index, *, opened, closed, drained):
        start, end, cutoff = self.slot(index)
        exact_int(opened, start, start + OPEN_SLOP_NS, "FIXTURE_WINDOW_OPEN")
        exact_int(
            closed,
            max(end, opened + WINDOW_SECONDS * NS),
            cutoff,
            "FIXTURE_WINDOW_CLOSE",
        )
        exact_int(drained, closed, cutoff, "FIXTURE_WINDOW_DRAIN")

    def reconcile_archive_ready(self, clock_and_bytes):
        low, high = (
            clock_and_bytes["ready_lower_ns"],
            clock_and_bytes["ready_upper_ns"],
        )
        earliest_end = clock_and_bytes["last_lower_ns"]
        need(
            low <= self.ready_observed_ns <= high + ARCHIVE_READY_SLACK_NS
            and self.slot(len(OFFSETS) - 1)[2] <= earliest_end,
            "FIXTURE_READY_CLOCK_DISAGREEMENT",
        )
