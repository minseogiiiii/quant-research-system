"""Real child/disk evidence with an accelerated observation clock, never live."""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from p0d32_fixture_controller import FixtureController
from p0d32_offline_policy import NS, READY_NS, RESERVE, SETUP_NS
from p0d32_shutdown import ShutdownUnverified
from p0f4_failure_diagnostics import read_diagnostic_file
from p0f4_process_guard import proc_session

CHILD = Path(__file__).resolve().with_name("p0d32_controller_child.fixture.mjs")


class LogicalClock:
    def __init__(self):
        self.ns = 100 * NS
        self.samples = []

    def __call__(self):
        return self.samples.pop(0) if self.samples else self.ns


class FixtureControllerTests(unittest.TestCase):
    def spawn(self, mode):
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP"))
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name).resolve()
        clock = LogicalClock()
        controller = FixtureController(
            work / "archive", start_ns=clock(), free_bytes=shutil.disk_usage(work).free,
            clock=clock,
        )
        self.assertIsNone(controller.reason)
        child = subprocess.Popen(
            ["node", str(CHILD), str(work), mode],
            env={"PATH": os.environ["PATH"], "P0D32_SYNTHETIC_ONLY": "1"},
            start_new_session=True,
            stdin=subprocess.DEVNULL,
        )
        self.addCleanup(self.reap, child)
        deadline = time.monotonic() + 5
        receipt = work / "receipt.json"
        while not receipt.exists() and child.poll() is None:
            if time.monotonic() >= deadline:
                self.fail("Synthetic receiver did not produce a readiness receipt")
            time.sleep(.01)
        if not receipt.is_file():
            self.fail("Synthetic receiver exited before its readiness receipt")
        return child, controller, clock, json.loads(read_diagnostic_file(receipt, 256))

    @staticmethod
    def reap(child):
        if child.poll() is None:
            child.kill()
        child.wait(timeout=2)

    def stop(self, ctl, child):
        now = time.monotonic_ns()
        r = ctl.close_fixture(child, escalate_ns=now + NS // 2, hard_ns=now + 3 * NS)
        self.assertEqual(proc_session(child.pid), {})
        self.assertTrue(r["synthetic_only"])
        self.assertFalse(r["market_observation_verified"])
        self.assertFalse(r["qualification_verified"])
        return r

    @staticmethod
    def usage(free_bytes):
        return dict(raw=1, archived=2, messages=1, rss=100, free_bytes=free_bytes,
                    next_raw=1, next_line=2)

    def test_sealed_readiness_then_logical_horizon_and_actual_graceful_close(self):
        child, ctl, clock, proof = self.spawn("normal")
        now = time.monotonic_ns()
        with self.assertRaisesRegex(ShutdownUnverified, "D32_FIXTURE_CLOSE_STATE"):
            ctl.close_fixture(child, escalate_ns=now + NS, hard_ns=now + 2 * NS)
        clock.ns += 20 * NS
        self.assertTrue(ctl.accept_fixture_ready(**proof))
        self.assertEqual(ctl.ready_ns, clock.ns)
        clock.ns += READY_NS - 1
        self.assertTrue(ctl.admit_fixture_record(**self.usage(RESERVE + 2)))
        clock.ns += 1
        self.assertFalse(ctl.admit_fixture_record(**self.usage(RESERVE + 2)))
        self.assertEqual(self.stop(ctl, child)["fence_reason"], "D32_READY_HORIZON")
        self.assertEqual(child.returncode, 0)

    def test_disk_fence_latches_and_ignoring_term_child_is_reaped(self):
        child, ctl, clock, proof = self.spawn("ignore")
        self.assertTrue(ctl.accept_fixture_ready(**proof))
        self.assertFalse(ctl.admit_fixture_record(**self.usage(RESERVE + 1)))
        clock.ns += READY_NS
        r = self.stop(ctl, child)
        self.assertEqual(r["fence_reason"], "D32_DISK_FENCE")
        self.assertEqual(r["shutdown_receipt"]["shutdown"], "KILL_REAPED")
        self.assertEqual(child.returncode, -signal.SIGKILL)

    def test_bad_pin_never_starts_clock_and_cannot_retry(self):
        child, ctl, _, proof = self.spawn("normal")
        self.assertFalse(ctl.accept_fixture_ready("0" * 64, proof["through"]))
        self.assertFalse(ctl.accept_fixture_ready(**proof))
        self.assertIsNone(ctl.ready_ns)
        self.assertEqual(self.stop(ctl, child)["fence_reason"], "D32_READY_EVIDENCE")

    def test_readiness_after_exact_setup_boundary_is_refused_before_accepting(self):
        child, ctl, clock, proof = self.spawn("normal")
        clock.ns += SETUP_NS
        self.assertFalse(ctl.accept_fixture_ready(**proof))
        self.assertIsNone(ctl.ready_ns)
        self.assertEqual(self.stop(ctl, child)["fence_reason"], "D32_SETUP_TIMEOUT")

    def test_disk_proof_straddling_setup_cutoff_cannot_arm_clock(self):
        child, ctl, clock, proof = self.spawn("normal")
        clock.samples = [clock.ns + SETUP_NS - 1, clock.ns + SETUP_NS]
        self.assertFalse(ctl.accept_fixture_ready(**proof))
        self.assertIsNone(ctl.ready_ns)
        self.assertEqual(self.stop(ctl, child)["fence_reason"], "D32_SETUP_TIMEOUT")

    def test_malformed_prospective_usage_fences_without_resuming(self):
        child, ctl, _, proof = self.spawn("normal")
        self.assertTrue(ctl.accept_fixture_ready(**proof))
        self.assertFalse(ctl.admit_fixture_record(raw=1))
        self.assertFalse(ctl.admit_fixture_record(**self.usage(RESERVE + 100)))
        self.assertEqual(self.stop(ctl, child)["fence_reason"], "D32_INVALID_COUNTER")
