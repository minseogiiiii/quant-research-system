import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from p0f4_offline_policy import NS, PolicyRejected
from p0f4_process_guard import ProcessGuard, proc_session


class ProcessGuardTests(unittest.TestCase):
    def test_real_samples_and_clean_wait(self):
        with (
            tempfile.TemporaryDirectory() as work,
            subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(.4)"],
                start_new_session=True,
            ) as child,
        ):
            now = time.monotonic_ns()
            guard = ProcessGuard(
                child, Path(work), started_ns=now, deadline_ns=now + 2 * NS
            )
            guard.tick()
            guard.tick()
            self.assertEqual(child.wait(timeout=2), 0)
            guard.close()
            self.assertFalse(proc_session(child.pid))
            result = guard.summary()
            self.assertGreater(result["peak_tree_rss_bytes"], 0)
            self.assertEqual(result["sample_count"], 2)
            self.assertEqual(len(result["sample_sha256"]), 64)
            self.assertGreaterEqual(result["observed_process_identities"], 1)

    def test_deadline_fails_and_sigkill_reaps_stubborn_worker(self):
        with (
            tempfile.TemporaryDirectory() as work,
            subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    "import signal,time; "
                    "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                    "print('ready', flush=True); time.sleep(8)",
                ],
                start_new_session=True,
                stdout=subprocess.PIPE,
            ) as child,
        ):
            now = time.monotonic_ns()
            guard = ProcessGuard(
                child, Path(work), started_ns=now, deadline_ns=now + 2 * NS
            )
            try:
                self.assertEqual(child.stdout.readline(), b"ready\n")
                guard.tick()
                with (
                    patch(
                        "p0f4_process_guard.time.monotonic_ns",
                        return_value=now + 3 * NS,
                    ),
                    self.assertRaisesRegex(PolicyRejected, "PROCESS_DEADLINE"),
                ):
                    guard.tick()
            finally:
                guard.close()
            self.assertEqual(child.returncode, -9)
            self.assertFalse(proc_session(child.pid))

    def test_never_signals_inherited_session(self):
        with (
            tempfile.TemporaryDirectory() as work,
            subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(.25)"],
            ) as child,
        ):
            now = time.monotonic_ns()
            with self.assertRaisesRegex(PolicyRejected, "CHILD_SESSION"):
                ProcessGuard(child, Path(work), started_ns=now, deadline_ns=now + NS)
            self.assertEqual(child.wait(timeout=2), 0)

    def test_session_scan_includes_separate_group(self):
        code = (
            "import os, subprocess, sys; "
            "p=subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(.5)'], "
            "process_group=0); print(p.pid, flush=True); p.wait()"
        )
        with subprocess.Popen(
            [sys.executable, "-c", code],
            start_new_session=True,
            stdout=subprocess.PIPE,
        ) as child:
            pid = int(child.stdout.readline())
            rows = proc_session(child.pid)
            self.assertIn(child.pid, rows)
            self.assertEqual(rows[pid][1], pid)
            self.assertNotEqual(pid, child.pid)
            self.assertEqual(child.wait(timeout=2), 0)
            self.assertFalse(proc_session(child.pid))


if __name__ == "__main__":
    unittest.main()
