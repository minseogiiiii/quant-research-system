"""Exercise existing Node collector against the offline fixture only."""

import json
import tempfile
import unittest
from pathlib import Path

from p0f4_process_guard import proc_session
from p0f_public_180s import PreflightRejected, assess, capture, coverage


class StartupRejected(RuntimeError):
    pass


class RefusingObserver:
    def prepare(self, work):
        return work / "not-created.sock"

    def start(self, pid):
        self.pid = pid
        raise StartupRejected("synthetic observer startup failure")


class CaptureWitnessTests(unittest.TestCase):
    def test_fixture_receipt_uses_real_collector_wait_and_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            root, pin, resources = capture(
                Path(folder).resolve() / "work", fixture=True, f4_fixture_guard=True,
            )
            result = assess(
                root, pin, fixture=True, duration=15,
                fixture_clock=resources["fixture_clock"],
            )
            m = json.loads((root / "manifest.json").read_bytes())
            m["chunks"][0]["archived_line_bytes"] += 1
            with self.assertRaisesRegex(PreflightRejected, "F4_SEAL_BYTES"):
                coverage(root, m, 15, fixture_clock=resources["fixture_clock"])
        witness = resources["fixture_process_witness"]
        counts = result["coverage"]["fixture_time_and_bytes"]
        self.assertEqual(counts["sealed_messages"], result["witness"]["messages"])
        self.assertGreater(counts["sealed_wire_bytes"], 0)
        self.assertGreater(
            counts["sealed_archive_line_bytes"], counts["sealed_wire_bytes"],
        )
        self.assertLessEqual(counts["offset_uncertainty_ns"], 10**9)
        self.assertEqual(witness["sample_count"], resources["sample_count"])
        self.assertEqual(witness["peak_tree_rss_bytes"],
                         resources["peak_sampled_tree_rss_bytes"])
        self.assertGreaterEqual(witness["sample_count"], 15)
        self.assertEqual(len(witness["sample_sha256"]), 64)
        self.assertTrue(witness["session_empty_after_wait"])
        self.assertTrue(result["witness"]["three_replay_parity"])
        self.assertFalse(result["research_admitted"])
        self.assertFalse(result["orders_enabled"])

    def test_startup_fault_does_not_leave_collector_session(self):
        observer = RefusingObserver()
        with (
            tempfile.TemporaryDirectory() as folder,
            self.assertRaisesRegex(StartupRejected, "startup failure"),
        ):
            capture(
                Path(folder).resolve() / "work", fixture=True, observer=observer,
                f4_fixture_guard=True,
            )
        self.assertFalse(proc_session(observer.pid))

    def test_public_mode_refused_before_workspace_or_subprocess(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve() / "work"
            with self.assertRaisesRegex(PreflightRejected, "F4_FIXTURE_ONLY"):
                capture(work, f4_fixture_guard=True)
            self.assertFalse(work.exists())


if __name__ == "__main__":
    unittest.main()
