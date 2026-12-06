"""Boundary witnesses for an inert D32 policy; does not instantiate a receiver."""

import unittest

import p0d32_offline_policy as p


class OfflineClockTests(unittest.TestCase):
    def setUp(self):
        self.t = 123 * p.NS

    def test_no_ready_fences_at_exact_45_seconds(self):
        self.assertIsNone(p.clock_fence(self.t, self.t + p.SETUP_NS - 1))
        self.assertEqual(p.clock_fence(self.t, self.t + p.SETUP_NS),
                         "D32_SETUP_TIMEOUT")

    def test_ready_horizon_is_not_anchored_to_process_start(self):
        ready = self.t + p.SETUP_NS - 1
        self.assertIsNone(p.clock_fence(self.t, ready + p.READY_NS - 1, ready))
        self.assertEqual(p.clock_fence(self.t, ready + p.READY_NS, ready),
                         "D32_READY_HORIZON")

    def test_wall_and_cleanup_deadlines_take_precedence(self):
        for elapsed, code in (
            (p.FENCE_NS, "D32_WALL_FENCE"),
            (p.HARD_NS - 1, "D32_WALL_FENCE"),
            (p.HARD_NS, "D32_HARD_TIMEOUT"),
        ):
            with self.subTest(elapsed=elapsed):
                self.assertEqual(p.clock_fence(self.t, self.t + elapsed, self.t), code)

    def test_invalid_or_late_ready_never_extends_wall(self):
        for ready in (self.t + p.SETUP_NS, self.t - 1, self.t + p.SETUP_NS + 2, True):
            with self.subTest(ready=ready):
                self.assertEqual(p.clock_fence(self.t, self.t + p.SETUP_NS + 1, ready),
                                 "D32_INVALID_READY_CLOCK")
        self.assertEqual(p.clock_fence(self.t, self.t - 1), "D32_INVALID_CLOCK")
        self.assertEqual(p.clock_fence(True, self.t), "D32_INVALID_CLOCK")


class OfflineResourceTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(raw=10, archived=20, messages=10, rss=100,
                        free_bytes=p.PREFLIGHT, next_raw=10, next_line=20)

    def fence(self, **overrides):
        return p.intake_fence(**(self.row | overrides))

    def test_exact_startup_reserve(self):
        self.assertEqual(p.startup_fence(p.PREFLIGHT - 1), "D32_PREFLIGHT_DISK")
        self.assertIsNone(p.startup_fence(p.PREFLIGHT))
        self.assertEqual(p.startup_fence(True), "D32_PREFLIGHT_DISK")

    def test_frame_count_and_byte_limits_apply_prospectively(self):
        self.assertIsNone(self.fence(next_line=p.FRAME))
        self.assertEqual(self.fence(next_line=p.FRAME + 1), "D32_FRAME_FENCE")
        self.assertIsNone(self.fence(messages=p.MESSAGES - 1))
        self.assertEqual(self.fence(messages=p.MESSAGES), "D32_MESSAGE_FENCE")
        self.assertIsNone(self.fence(archived=p.BUDGET - 20))
        self.assertEqual(
            self.fence(raw=p.BUDGET - 9, archived=p.BUDGET - 9), "D32_BYTE_FENCE"
        )
        self.assertEqual(self.fence(archived=p.BUDGET - 19), "D32_BYTE_FENCE")

    def test_disk_budget_holds_after_write_and_rss_fences_at_cap(self):
        self.assertIsNone(self.fence(free_bytes=p.RESERVE + 20, rss=p.RSS - 1))
        self.assertEqual(self.fence(free_bytes=p.RESERVE + 19), "D32_DISK_FENCE")
        self.assertEqual(self.fence(rss=p.RSS), "D32_RSS_FENCE")

    def test_untrusted_counters_do_not_use_coercion(self):
        for bad in (True, -1, 1.5, 2**63):
            with self.subTest(bad=bad):
                self.assertEqual(self.fence(messages=bad), "D32_INVALID_COUNTER")
        self.assertEqual(self.fence(next_raw=21), "D32_INVALID_COUNTER")
        self.assertEqual(self.fence(raw=21, archived=20), "D32_INVALID_COUNTER")
