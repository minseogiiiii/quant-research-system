"""Synthetic boundary and fault probes for the offline operational gate."""

import unittest

from p0f4_offline_policy import NS, PolicyRejected, f3_archive, make_plan, resources
from q293_long_policy import DISK_RESERVE, GIB, budgets

START, READY, END = 0, 10 * NS, 1810 * NS
RAW, ARCHIVE = budgets(1800)
MIN_DISK = DISK_RESERVE + ARCHIVE + GIB


def trace():
    return [
        (i * NS, 3 * GIB, MIN_DISK if i == 0 else DISK_RESERVE) for i in range(1811)
    ]


def assess(samples=None, **overrides):
    inputs = {
        "start": START,
        "ready": READY,
        "end": END,
        "raw_bytes": RAW,
        "archive_bytes": ARCHIVE,
        "child_gone": True,
    }
    return resources(trace() if samples is None else samples, **(inputs | overrides))


class OperationalPolicyTests(unittest.TestCase):
    def test_budget_and_window_plan_never_authorizes(self):
        plan = make_plan(MIN_DISK)
        slots = plan["sse_windows_start_duration_seconds"]
        self.assertEqual((RAW, ARCHIVE), (1_260_000_000, 1_620_000_000))
        self.assertEqual(len(slots), 7)
        self.assertEqual(sum(duration for _, duration in slots), 1560)
        self.assertTrue(
            all(a + d < b for (a, d), (b, _) in zip(slots[:-1], slots[1:], strict=True))
        )
        self.assertLess(slots[-1][0] + slots[-1][1], plan["duration_seconds"])
        self.assertFalse(plan["live_30m_approved"])
        self.assertFalse(plan["five_hour_approved"])

    def test_low_initial_disk_rejects(self):
        with self.assertRaisesRegex(PolicyRejected, "DISK_PREFLIGHT"):
            make_plan(MIN_DISK - 1)

    def test_exact_edge_samples_pass_offline_only(self):
        report = assess()
        self.assertTrue(report["offline_policy_pass"])
        self.assertEqual(report["sample_count"], 1811)
        self.assertFalse(report["live_30m_approved"])

    def test_gap_and_final_monitor_loss_reject(self):
        events = trace()
        del events[100]
        with self.assertRaisesRegex(PolicyRejected, "SAMPLE_CLOCK_OR_GAP"):
            assess(events)
        with self.assertRaisesRegex(PolicyRejected, "FINAL_SAMPLE_GAP"):
            assess(trace()[:-2])
        mutated = trace()
        mutated.insert(20, mutated[19])
        with self.assertRaisesRegex(PolicyRejected, "SAMPLE_CLOCK_OR_GAP"):
            assess(mutated)

    def test_resource_spikes_reject(self):
        for rss, free, code in (
            (3 * GIB + 1, DISK_RESERVE, "RSS_BOUND"),
            (3 * GIB, DISK_RESERVE - 1, "DISK_RESERVE"),
        ):
            rows = trace()
            rows[99] = (99 * NS, rss, free)
            with self.subTest(code=code), self.assertRaisesRegex(PolicyRejected, code):
                assess(rows)

    def test_missing_cleanup_or_incomplete_duration_rejects(self):
        for changes, code in (
            ({"child_gone": False}, "CHILD_NOT_REAPED"),
            ({"child_gone": 1}, "CHILD_NOT_REAPED"),
            ({"ready": READY + 1}, "READY_DURATION"),
            ({"ready": 100 * NS, "end": 1900 * NS}, "PROCESS_DEADLINE"),
            ({"raw_bytes": RAW + 1}, "RAW_CAP"),
            ({"archive_bytes": ARCHIVE + 1}, "ARCHIVE_CAP"),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(PolicyRejected, code):
                assess(**changes)

    def test_unpinned_artifact_rejected_before_parsing(self):
        with self.assertRaisesRegex(PolicyRejected, "F3_ARTIFACT_PIN"):
            f3_archive(b"synthetic or wrong archive")
