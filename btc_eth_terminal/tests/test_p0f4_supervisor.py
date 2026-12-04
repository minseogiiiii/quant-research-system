"""Real Linux subprocess/clock failure probes; never launches a market source."""

import tempfile
import time
import unittest
from pathlib import Path
from subprocess import Popen
from sys import executable
from unittest.mock import Mock

from p0f4_offline_policy import PolicyRejected
from p0f4_process_guard import proc_session
from p0f4_supervisor import receiver_env, supervise_started_receiver


class SupervisorTests(unittest.TestCase):
    def test_fixed_child_environment_is_minimal(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            env = receiver_env(work, work / "tap.sock", 3, path="/usr/bin:/bin")
            self.assertEqual(env["SOAK_DURATION_SECONDS"], "1800")
            self.assertEqual(env["SOAK_ARCHIVE_BUDGET_BYTES"], "500000000")
            self.assertEqual(env["SOAK_RAW_BUDGET_BYTES"], "500000000")
            self.assertNotIn("NODE_OPTIONS", env)
            self.assertNotIn("P0E_REAL_PREFLIGHT", env)
            with self.assertRaisesRegex(PolicyRejected, "SUPERVISOR_TAP"):
                receiver_env(work, work / "other.sock", 3, path="/usr/bin:/bin")

    def test_failure_while_child_is_running_stops_and_reaps_it(self):
        obs = Mock()
        obs.checkpoint.side_effect = PolicyRejected("TEST_EARLY_EOF")
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            with (work / "log").open("wb") as log:
                start = time.monotonic_ns()
                child = Popen(
                    [executable, "-c", "import time; time.sleep(30)"],
                    cwd=work,
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                )
                with self.assertRaisesRegex(PolicyRejected, "TEST_EARLY_EOF"):
                    supervise_started_receiver(
                        child,
                        work=work,
                        started_ns=start,
                        observer=obs,
                        log=log,
                    )
                self.assertIsNotNone(child.poll())
                self.assertFalse(proc_session(child.pid))
        obs.finish.assert_not_called()

    def test_monitor_initialization_failure_also_reaps_owned_child(self):
        obs = Mock()
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            with (work / "log").open("wb") as log:
                child = Popen(
                    [executable, "-c", "import time; time.sleep(30)"],
                    cwd=work,
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                )
                with self.assertRaisesRegex(PolicyRejected, "MONITOR_DEADLINE"):
                    supervise_started_receiver(
                        child,
                        work=work,
                        started_ns=time.monotonic_ns() + 10**9,
                        observer=obs,
                        log=log,
                    )
                self.assertIsNotNone(child.poll())
                self.assertFalse(proc_session(child.pid))
        obs.start.assert_not_called()

    def test_expected_exit_number_without_receiver_clock_cannot_pass(self):
        obs = Mock()
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            with (work / "log").open("wb") as log:
                start = time.monotonic_ns()
                child = Popen(
                    [executable, "-c", "import sys,time;time.sleep(.35);sys.exit(2)"],
                    cwd=work,
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                )
                with self.assertRaisesRegex(PolicyRejected, "CLOCK_MARKERS_REQUIRED"):
                    supervise_started_receiver(
                        child,
                        work=work,
                        started_ns=start,
                        observer=obs,
                        log=log,
                    )
                self.assertEqual(child.returncode, 2)
                self.assertFalse(proc_session(child.pid))
        obs.verify_producer_clock.assert_not_called()
