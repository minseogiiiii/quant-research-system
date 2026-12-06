"""Real owned Linux child termination, with no socket or market source."""

import os
import signal
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from p0d32_shutdown import NS, ShutdownUnverified, close_owned_session
from p0f4_process_guard import proc_session

FIXTURE = """
import signal
import time
import sys
if sys.argv[1] == 'ignore':
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
print('ready', flush=True)
while True:
    time.sleep(.02)
"""


class ShutdownWitnessTests(unittest.TestCase):
    def spawn(self, mode, *, separate=True):
        child = subprocess.Popen(
            [sys.executable, "-I", "-c", FIXTURE, mode],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=separate,
            env={},
        )
        self.addCleanup(child.stdout.close)
        self.addCleanup(self.reap, child)
        self.assertEqual(child.stdout.readline().strip(), b"ready")
        return child

    @staticmethod
    def reap(child):
        if child.poll() is None:
            child.kill()
        child.wait(timeout=2)

    def close(self, child):
        start = time.monotonic_ns()
        result = close_owned_session(
            child, escalate_ns=start + NS // 4, hard_ns=start + 3 * NS
        )
        self.assertEqual(proc_session(child.pid), {})
        self.assertTrue(result["session_empty"])
        self.assertGreaterEqual(result["elapsed_ns"], 0)
        return result

    def test_term_reaps_cooperative_process_on_real_kernel(self):
        result = self.close(self.spawn("normal"))
        self.assertEqual(result["shutdown"], "TERM_REAPED")
        self.assertEqual(result["exit_status"], -signal.SIGTERM)

    def test_ignoring_term_escalates_and_reaps_on_real_kernel(self):
        result = self.close(self.spawn("ignore"))
        self.assertEqual(result["shutdown"], "KILL_REAPED")
        self.assertEqual(result["exit_status"], -signal.SIGKILL)
        self.assertGreaterEqual(result["elapsed_ns"], NS // 4 - NS // 50)

    def test_foreign_group_and_invalid_deadline_are_not_signalled(self):
        child = self.spawn("ignore", separate=False)
        self.assertEqual(os.getsid(child.pid), os.getsid(0))
        start = time.monotonic_ns()
        with self.assertRaisesRegex(ShutdownUnverified, "DEADLINE"):
            close_owned_session(child, escalate_ns=start, hard_ns=start + NS)
        with self.assertRaisesRegex(ShutdownUnverified, "OWNERSHIP"):
            close_owned_session(
                child, escalate_ns=start + NS // 4, hard_ns=start + 3 * NS
            )
        self.assertIsNone(child.poll())

    def test_stalled_host_reports_unverified_not_a_late_success(self):
        child = self.spawn("ignore")
        start = time.monotonic_ns()
        with (
            patch("p0d32_shutdown.time.monotonic_ns",
                  side_effect=[start, start + 4 * NS]),
            self.assertRaisesRegex(ShutdownUnverified, "UNVERIFIED"),
        ):
            close_owned_session(
                child, escalate_ns=start + NS // 4, hard_ns=start + 3 * NS
            )
        self.assertEqual(child.wait(timeout=2), -signal.SIGKILL)
        self.assertEqual(proc_session(child.pid), {})
