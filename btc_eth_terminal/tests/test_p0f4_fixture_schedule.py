import tempfile
import unittest
from pathlib import Path

from p0f4_fixture_schedule import OFFSETS, FixtureSchedule
from p0f4_offline_policy import NS, PolicyRejected
from p0f_public_180s import (
    F4_SEGMENTED_FIXTURE_DURATION,
    PreflightRejected,
    assess,
    capture,
)


def healthy():
    return {
        "mode": "ARCHIVE_SIMULATION",
        "status": "HEALTHY",
        "live_feed": False,
        "trading_enabled": False,
        "execution_authorized": False,
        "session_id": "a" * 32,
        "connection_gaps": 0,
        "snapshots": ["BTC-USD", "ETH-USD"],
    }


class ScheduleTests(unittest.TestCase):
    def test_seven_slots_are_distinct_and_leave_shutdown_margin(self):
        schedule = FixtureSchedule.from_health(healthy(), 100 * NS)
        self.assertEqual(OFFSETS, (2, 6, 10, 14, 18, 22, 26))
        previous = schedule.ready_observed_ns
        for i in range(len(OFFSETS)):
            start, end, cutoff = schedule.slot(i)
            self.assertGreaterEqual(start, previous)
            schedule.check_window(i, opened=start, closed=end, drained=end + NS // 2)
            previous = cutoff
        self.assertEqual(previous, 133 * NS)
        archive = {
            "ready_lower_ns": 99 * NS,
            "ready_upper_ns": 100 * NS,
            "last_lower_ns": 135 * NS,
        }
        schedule.reconcile_archive_ready(archive)
        archive["last_lower_ns"] = 132 * NS
        with self.assertRaisesRegex(PolicyRejected, "FIXTURE_READY_CLOCK_DISAGREEMENT"):
            schedule.reconcile_archive_ready(archive)

    def test_reject_late_drain_gapped_or_restarted_source(self):
        schedule = FixtureSchedule.from_health(healthy(), 100 * NS)
        start, end, cutoff = schedule.slot(3)
        with self.assertRaisesRegex(PolicyRejected, "FIXTURE_WINDOW_DRAIN"):
            schedule.check_window(3, opened=start, closed=end, drained=cutoff + 1)
        with self.assertRaisesRegex(PolicyRejected, "FIXTURE_WINDOW_CLOSE"):
            schedule.check_window(3, opened=start + 1, closed=end, drained=end)
        for change in (
            {"live_feed": True},
            {"connection_gaps": 1},
            {"session_id": "b" * 32},
            {"snapshots": ["BTC-USD"]},
        ):
            with (
                self.subTest(change=change),
                self.assertRaisesRegex(
                    PolicyRejected,
                    "FIXTURE_READINESS",
                ),
            ):
                schedule.check_health({**healthy(), **change})

    def test_extended_duration_rejected_without_both_fixture_flags(self):
        with tempfile.TemporaryDirectory() as parent:
            work = Path(parent).resolve() / "work"
            for fixture in (True, False):
                with self.assertRaisesRegex(
                    PreflightRejected, "F4_SEGMENTED_FIXTURE_ONLY"
                ):
                    capture(work, fixture=fixture, f4_segmented_fixture=True)
                self.assertFalse(work.exists())

    def test_bounded_35s_fixture_provides_clock_and_seal_evidence(self):
        with tempfile.TemporaryDirectory() as parent:
            root, pin, process = capture(
                Path(parent).resolve() / "work",
                fixture=True,
                f4_fixture_guard=True,
                f4_segmented_fixture=True,
            )
            result = assess(
                root,
                pin,
                fixture=True,
                duration=F4_SEGMENTED_FIXTURE_DURATION,
                fixture_clock=process["fixture_clock"],
            )
        coverage = result["coverage"]
        self.assertGreaterEqual(coverage["receiver_ready_span_ns"], 35 * NS)
        self.assertGreater(coverage["fixture_time_and_bytes"]["sealed_messages"], 100)
        self.assertFalse(result["research_admitted"])
        self.assertFalse(result["orders_enabled"])
