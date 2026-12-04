"""Exercise strict producer first-gap shutdown without external market access."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from p0f_public_180s import COLLECTOR, MOCK


def run_producer(work, *, preload=True, **overrides):
    env = {
        "PATH": os.environ["PATH"],
        "P0E_QUARANTINE_CANDIDATE": "1",
        "P0F4_QUALIFICATION_MODE": "fixture-v1",
        "SOAK_TEST_FIXTURE": "1",
        "V36_TAP_FIXTURE_MODE": "1",
        "SOAK_DURATION_SECONDS": "15",
        "SOAK_RAW_BUDGET_BYTES": "10500000",
        "SOAK_ARCHIVE_BUDGET_BYTES": "13500000",
    } | overrides
    if env["P0F4_QUALIFICATION_MODE"] is None:
        del env["P0F4_QUALIFICATION_MODE"]
    return subprocess.run(
        ["node", *(["--import", str(MOCK)] if preload else []), str(COLLECTOR)],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        timeout=12,
        check=False,
    )


class ProducerFixtureTests(unittest.TestCase):
    def test_first_sequence_gap_seals_quarantine_without_new_epoch(self):
        with tempfile.TemporaryDirectory() as work:
            (Path(work) / "inject_fault").touch()
            run = run_producer(work, Q292_SYNTHETIC_FAULT="sequence")
            self.assertEqual(run.returncode, 2, run.stderr)
            (path,) = Path(work).glob("soak_evidence/*/manifest.json")
            manifest = json.loads(path.read_bytes())
            self.assertTrue(manifest["finished"])
            self.assertTrue(manifest["synthetic_fixture"])
            self.assertFalse(manifest["ready_for_research"])
            self.assertFalse(manifest["orders_enabled"])
            self.assertEqual(manifest["finish_reason"], "P0F4_FIRST_SOURCE_FAULT")
            self.assertEqual(manifest["total_reconnects"], 0)
            (conn,) = manifest["connections"]
            self.assertTrue(conn["integrity_fault"])
            self.assertEqual(conn["state"], "QUARANTINED")
            self.assertGreaterEqual(conn["messages"], 1)
            (fault,) = manifest["faults"]
            self.assertIn("SEQUENCE_GAP", fault["reason"])

    def test_oversized_first_snapshot_never_commits(self):
        with tempfile.TemporaryDirectory() as work:
            run = run_producer(work, SOAK_RAW_BUDGET_BYTES="1024")
            self.assertEqual(run.returncode, 2, run.stderr)
            (path,) = Path(work).glob("soak_evidence/*/manifest.json")
            manifest = json.loads(path.read_bytes())
            self.assertTrue(manifest["finished"])
            self.assertEqual(manifest["finish_reason"], "NONRECOVERABLE_STORAGE_LIMIT")
            self.assertEqual(manifest["total_reconnects"], 0)
            self.assertEqual(manifest["messages"], 0)
            self.assertEqual(manifest["chunks"], [])
            (fault,) = manifest["faults"]
            self.assertIn("SIZE_CAP", fault["reason"])

    def test_strict_profile_rejects_scope_drift_before_creating_archive(self):
        changes = (
            {
                "SOAK_TEST_FIXTURE": "0",
                "V36_TAP_FIXTURE_MODE": "",
                "P0E_REAL_PREFLIGHT": "1",
            },
            {"SOAK_DURATION_SECONDS": "1800"},
            {"SOAK_ARCHIVE_BUDGET_BYTES": "500000001"},
            {"SOAK_RAW_BUDGET_BYTES": "500000001"},
            {"P0F4_QUALIFICATION_MODE": "unknown"},
        )
        for patch in changes:
            with self.subTest(patch=patch), tempfile.TemporaryDirectory() as work:
                run = run_producer(
                    work, preload=patch.get("SOAK_TEST_FIXTURE") != "0", **patch
                )
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("P0F4_QUALIFICATION_FIXTURE_ONLY", run.stderr)
                self.assertFalse((Path(work) / "soak_evidence").exists())

    def test_original_uninstrumented_public_duration_gate_remains_180_seconds(self):
        with tempfile.TemporaryDirectory() as work:
            run = run_producer(
                work,
                preload=False,
                P0F4_QUALIFICATION_MODE=None,
                SOAK_TEST_FIXTURE="0",
                V36_TAP_FIXTURE_MODE="",
                SOAK_DURATION_SECONDS="181",
                P0E_REAL_PREFLIGHT="1",
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("P0E_REAL_PREFLIGHT_GATED", run.stderr)
            self.assertFalse((Path(work) / "soak_evidence").exists())
