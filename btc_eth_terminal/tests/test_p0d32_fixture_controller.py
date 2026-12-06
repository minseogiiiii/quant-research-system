"""Real child/disk evidence with an accelerated observation clock, never live."""

import hashlib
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
from p0d32_offline_policy import NS, READY_NS, RESERVE, RSS, SETUP_NS
from p0d32_shutdown import ShutdownUnverified
from p0f4_failure_diagnostics import read_diagnostic_file
from p0f4_process_guard import proc_session
from q293_long_policy import process_sample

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
            work / "archive",
            start_ns=clock(),
            free_bytes=shutil.disk_usage(work).free,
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
            time.sleep(0.01)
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
        return dict(
            raw=1,
            archived=2,
            messages=1,
            rss=100,
            free_bytes=free_bytes,
            next_raw=1,
            next_line=2,
        )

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

    def test_actual_rss_excursion_fences_before_next_frame_and_reaps(self):
        memory = Path("/proc/meminfo").read_text().splitlines()
        (available,) = (
            int(row.split()[1]) * 1024
            for row in memory
            if row.startswith("MemAvailable:")
        )
        self.assertGreaterEqual(available, 2 * 1024**3, "RSS test host too small")
        group = Path("/sys/fs/cgroup")
        limit = group / "memory.max"
        if limit.is_file() and (limit_text := limit.read_text().strip()).isdecimal():
            used = int((group / "memory.current").read_text())
            self.assertGreaterEqual(int(limit_text) - used, 1024**3)
        child, ctl, _, proof = self.spawn("rss-load")
        self.assertTrue(ctl.accept_fixture_ready(**proof))
        root = Path(child.args[2]) / "archive"
        manifest_path = root / "manifest.json"
        initial = json.loads(manifest_path.read_bytes())
        self.assertEqual(initial["messages"], 2)
        base = process_sample(child.pid)
        self.assertEqual(base["process_count"], 1)
        self.assertGreater(base["rss_bytes"], 0)
        self.assertLess(base["rss_bytes"], RSS)
        child.send_signal(signal.SIGUSR2)
        deadline = time.monotonic() + 5
        while True:
            self.assertIsNone(child.poll())
            sample = process_sample(child.pid)
            self.assertEqual(sample["identity"], base["identity"])
            rss = sample["rss_bytes"]
            if rss >= RSS:
                break
            self.assertLess(time.monotonic(), deadline, "RSS limit was not reached")
            time.sleep(0.01)
        usage = {
            "raw": initial["bytes"],
            "archived": initial["resource_telemetry"]["archived_jsonl_bytes"],
            "messages": 2,
            "rss": rss,
            "free_bytes": shutil.disk_usage(root).free,
            "next_raw": 100,
            "next_line": 320,
        }
        self.assertFalse(ctl.admit_fixture_record(**usage))
        self.assertFalse(
            ctl.admit_fixture_record(**(usage | {"rss": base["rss_bytes"]}))
        )
        outcome = self.stop(ctl, child)
        self.assertEqual(outcome["fence_reason"], "D32_RSS_FENCE")
        self.assertEqual(child.returncode, 0)
        final = json.loads(manifest_path.read_bytes())
        self.assertTrue(final["finished"])
        self.assertFalse(final["ready_for_research"])
        self.assertFalse(final["orders_enabled"])
        self.assertEqual(final["messages"], 2)
        self.assertEqual(final["chunks"], initial["chunks"])
        for chunk in final["chunks"]:
            payload = (root / chunk["file"]).read_bytes()
            self.assertEqual(
                hashlib.sha256(payload).hexdigest(), chunk["archive_sha256"]
            )
        print(
            "D32_REAL_RSS_FENCE",
            json.dumps(
                {
                    "synthetic": True,
                    "base_rss_bytes": base["rss_bytes"],
                    "rss_bytes": rss,
                    "limit_bytes": RSS,
                    "archived_messages": final["messages"],
                    "reaped": True,
                    "market_observation_verified": False,
                },
                sort_keys=True,
            ),
            flush=True,
        )
