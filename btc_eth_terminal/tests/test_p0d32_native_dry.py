"""Prove the exact dry runtime and reject a purported live transition."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from p0d32_native_dry import (
    EXPECTED,
    SCRIPT,
    DryRejected,
    pinned_empty_archive,
    run_native_dry,
)


class NativeDryTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP"))
        self.addCleanup(t.cleanup)
        self.work = Path(t.name).resolve()

    def test_native_dry_exact_profile_reaps_worker_and_remains_unarmed(self):
        with patch.dict(os.environ, {"GH_TOKEN": "synthetic", "NODE_OPTIONS": "bad"}):
            r = run_native_dry(dict(EXPECTED), self.work)
        self.assertEqual(r["capture_messages"], 0)
        self.assertTrue(r["session_empty_after_wait"])
        self.assertFalse(r["ready_clock_started"])
        self.assertFalse(r["armed"])
        self.assertFalse(r["first_scope_consumed"])
        self.assertFalse(r["market_observation_verified"])
        self.assertFalse(r["qualification_verified"])
        self.assertRegex(r["manifest_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(list(self.work.iterdir()), [])
        allowed = {k: v for k, v in r.items() if k != "elapsed_ns"}
        print("D32_NATIVE_DRY", json.dumps(allowed, sort_keys=True), flush=True)

    def test_scope_drift_refused_before_child_or_temp_directory(self):
        for change in (
            {"mode": "live"}, {"reconnects": 1}, {"orders": 0},
            {"hard_deadline_ns": EXPECTED["hard_deadline_ns"] + 1},
            {"approved": True},
        ):
            with (
                self.subTest(change=change),
                patch("p0d32_native_dry.subprocess.Popen") as p,
            ):
                with self.assertRaisesRegex(DryRejected, "D32_PRECONNECT_ONLY"):
                    run_native_dry(dict(EXPECTED) | change, self.work)
                p.assert_not_called()
                self.assertEqual(list(self.work.iterdir()), [])

    def test_inadequate_volume_refuses_before_spawn(self):
        with (
            patch("p0d32_native_dry.shutil.disk_usage") as use,
            patch("p0d32_native_dry.subprocess.Popen") as p,
        ):
            use.return_value.free = 1
            with self.assertRaisesRegex(DryRejected, "D32_PREFLIGHT_DISK"):
                run_native_dry(dict(EXPECTED), self.work)
            p.assert_not_called()

    def test_native_cli_itself_rejects_live_and_credential_env(self):
        for mode, extra in (
            ("--live", {}), ("--preconnect-only", {"GH_TOKEN": "synthetic"})
        ):
            with self.subTest(mode=mode, extra=extra):
                r = subprocess.run(
                    ["node", str(SCRIPT), mode, str(self.work)],
                    env={"PATH": os.environ["PATH"], "P0D32_NO_SOCKET": "1"} | extra,
                    capture_output=True, check=False, timeout=4,
                )
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(b"D32_PRECONNECT_ONLY", r.stderr)
                self.assertEqual(list(self.work.iterdir()), [])

    def test_independent_witness_rejects_mutated_ready_or_ingress_status(self):
        subprocess.run(
            ["node", str(SCRIPT), "--preconnect-only", str(self.work)],
            env={"PATH": os.environ["PATH"], "P0D32_NO_SOCKET": "1"},
            check=True, timeout=4,
        )
        self.assertRegex(pinned_empty_archive(self.work), r"^[0-9a-f]{64}$")
        path = self.work / "archive" / "manifest.json"
        clean = json.loads(path.read_bytes())
        for change in (
            {"ready_for_research": True}, {"orders_enabled": True},
            {"capture_window_start_ready_utc": "2026-01-01T00:00:00Z"},
        ):
            with self.subTest(change=change):
                path.write_text(json.dumps(clean | change))
                with self.assertRaisesRegex(DryRejected, "D32_DRY_MANIFEST"):
                    pinned_empty_archive(self.work)
