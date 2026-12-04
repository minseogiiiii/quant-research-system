"""Actual subprocess + worker + independent audit; fixture never promoted."""
import hashlib
import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from audit_soak import audit
from independent_soak_replay import replay

ROOT = Path(__file__).resolve().parents[1]
COLLECTOR = ROOT / "scripts/p0e_quarantine_collector.mjs"
MOCK = ROOT / "tests/q292_dual_source_mock.mjs"


class QuarantineCollectorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.env = {
            "PATH": os.environ["PATH"],
            "P0E_QUARANTINE_CANDIDATE": "1",
            "SOAK_TEST_FIXTURE": "1",
            "V36_TAP_FIXTURE_MODE": "1",
            "SOAK_DURATION_SECONDS": "15",
            "SOAK_DISK_RESERVE_BYTES": "0",
            "SOAK_RAW_BUDGET_BYTES": "50000000",
            "SOAK_ARCHIVE_BUDGET_BYTES": "50000000",
        }

    def exercise(self, fault=""):
        env = {**self.env, "Q292_SYNTHETIC_FAULT": fault}
        p = subprocess.Popen(
            ["node", "--import", str(MOCK), str(COLLECTOR)],
            cwd=self.root, env=env, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
        )
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                roots = list((self.root / "soak_evidence").glob("coinbase*"))
                if roots and (roots[0] / "manifest.json").exists():
                    root = roots[0]
                    break
                self.assertIsNone(p.poll())
                time.sleep(.05)
            else:
                self.fail("collector startup timeout")
            time.sleep(1.2)
            if fault:
                (self.root / "inject_fault").touch()
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    m = json.loads((root / "manifest.json").read_bytes())
                    if len(m["connections"]) == 2:
                        break
                    self.assertIsNone(p.poll())
                    time.sleep(.05)
                else:
                    self.fail("epoch rotation timeout")
                time.sleep(1.5)
            p.send_signal(signal.SIGTERM)
            stdout, stderr = p.communicate(timeout=10)
            self.assertEqual(p.returncode, 2, (stdout, stderr))
        finally:
            if p.poll() is None:
                p.kill()
                p.communicate(timeout=5)
        m = json.loads((root / "manifest.json").read_bytes())
        self.assertEqual(m["adapter_variant"], "P0E_QUARANTINE_EPOCH_WRITER")
        self.assertTrue(m["production_candidate_never_admit"])
        self.assertTrue(m["synthetic_fixture"])
        self.assertFalse(m["ready_for_research"])
        self.assertFalse(m["orders_enabled"])
        self.assertEqual(m["capture_window_target_seconds"], 15)
        a, b = audit(root), replay(root)
        self.assertEqual(a["books_final"], b["books_final"])
        self.assertEqual(a["message_count"], b["messages"])
        self.assertEqual(a["status"], "ARCHIVED_BUT_NOT_ADMITTED")
        self.assertEqual(m["messages"], m["resource_telemetry"]["disk_checks"])
        return root, m

    def test_clean_quarantined_actual_subprocess(self):
        _, m = self.exercise()
        self.assertEqual(len(m["connections"]), 1)
        self.assertEqual(m["faults"], [])
        self.assertGreater(m["messages"], 4)

    def test_sequence_gap_rejected_raw_and_epoch_barrier(self):
        root, m = self.exercise("sequence")
        self.assertEqual(len(m["connections"]), 2)
        self.assertIn("SEQUENCE_GAP", m["faults"][0]["reason"])
        r = m["connections"][0]["rejected_raw_receipt"]
        data = (root / r["file"]).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), r["raw_sha256"])
        self.assertEqual(len(data), r["retained_bytes"])
        self.assertEqual(r["status"], "RETAINED")
        self.assertEqual(
            json.loads(data)["sequence_num"], m["connections"][0]["last_sequence"] + 2
        )

    def test_duplicate_snapshot_raw_receipt(self):
        root, m = self.exercise("duplicate")
        r = m["connections"][0]["rejected_raw_receipt"]
        data = (root / r["file"]).read_bytes()
        duplicate = m["connections"][0]["duplicate_snapshot_receipt"]
        self.assertEqual(hashlib.sha256(data).hexdigest(), duplicate["raw_sha256"])
        self.assertEqual(r["raw_sha256"], duplicate["raw_sha256"])
        self.assertEqual(
            duplicate["previous_committed_sequence"],
            m["connections"][0]["last_sequence"],
        )

    def test_heartbeat_only_stall_fences_even_with_l2_updates(self):
        _, m = self.exercise("heartbeat")
        self.assertEqual(len(m["connections"]), 2)
        self.assertIn("HEARTBEAT_STALE_FORCE_CLOSE", m["faults"][0]["reason"])
        first = m["connections"][0]
        self.assertGreater(first["updates"]["BTC-USD"], first["heartbeat_count"])
        self.assertGreater(first["updates"]["ETH-USD"], first["heartbeat_count"])
        self.assertTrue(first["integrity_fault"])
        self.assertNotIn("rejected_raw_receipt", first)
        self.assertGreater(m["connections"][1]["heartbeat_count"], 0)

    def test_unguarded_real_mode_rejected_before_archive(self):
        env = {**self.env, "SOAK_TEST_FIXTURE": "0"}
        env.pop("V36_TAP_FIXTURE_MODE")
        p = subprocess.run(
            ["node", str(COLLECTOR)], cwd=self.root, env=env,
            capture_output=True, text=True, timeout=5,
        )
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("P0E_REAL_PREFLIGHT_GATED", p.stderr)
        self.assertFalse((self.root / "soak_evidence").exists())

    def test_fixture_cannot_impersonate_real_source(self):
        env = {**self.env, "SOAK_TEST_FIXTURE": "0", "P0E_REAL_PREFLIGHT": "1"}
        env.pop("V36_TAP_FIXTURE_MODE")
        p = subprocess.run(
            ["node", "--import", str(MOCK), str(COLLECTOR)], cwd=self.root,
            env=env, capture_output=True, text=True, timeout=5,
        )
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse((self.root / "soak_evidence").exists())
