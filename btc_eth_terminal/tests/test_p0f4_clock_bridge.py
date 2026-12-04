import unittest
from pathlib import Path

from p0f4_clock_bridge import FixtureClock, verify_span
from p0f4_offline_policy import NS, PolicyRejected


class FixtureClockTests(unittest.TestCase):
    def test_different_origin_and_exit_marker_before_wait(self):
        clock = FixtureClock(Path("."), 10 * NS)
        clock.anchors = {
            "start": (10 * NS, 10 * NS + 100, 2 * NS),
            "exit": (10 * NS, 26 * NS + 40, 18 * NS),
        }
        bridge = clock.seal(26 * NS + 50)
        self.assertEqual(bridge["offset_lower_ns"], 8 * NS)
        self.assertEqual(bridge["offset_upper_ns"], 8 * NS + 40)
        result = verify_span(bridge, 2 * NS + 1, 17 * NS)
        self.assertEqual(result["ready_lower_ns"], 10 * NS + 1)
        self.assertEqual(result["last_upper_ns"], 25 * NS + 40)

    def test_reject_missing_wide_inconsistent_or_backward_anchors(self):
        cases = [
            ({}, "CLOCK_MARKERS_REQUIRED"),
            ({"start": (10, NS + 11, 20), "exit": (10, 3 * NS, 100)},
             "CLOCK_START_UNCERTAINTY"),
            ({"start": (10, 20, 30), "exit": (10, 200, 41)}, "CLOCK_INTERVAL_EMPTY"),
            ({"start": (10, 20, 30), "exit": (10, 100, 5)}, "CLOCK_MARKER_ORDER"),
        ]
        for anchors, code in cases:
            with self.subTest(code=code), self.assertRaisesRegex(PolicyRejected, code):
                clock = FixtureClock(Path("."), 10)
                clock.anchors = anchors
                clock.seal(2 * NS if code == "CLOCK_START_UNCERTAINTY" else 20)

    def test_reject_archive_after_exit(self):
        clock = {
            "node_start_ns": 10, "node_exit_ns": 80,
            "offset_lower_ns": 10, "offset_upper_ns": 20,
            "os_start_ns": 20, "os_exit_observed_ns": 90,
        }
        with self.assertRaisesRegex(PolicyRejected, "CLOCK_CAPTURE_ORDER"):
            verify_span(clock, 15, 81)
        with self.assertRaisesRegex(PolicyRejected, "CLOCK_CAPTURE_OUTSIDE_PROCESS"):
            verify_span(clock, 15, 79)
