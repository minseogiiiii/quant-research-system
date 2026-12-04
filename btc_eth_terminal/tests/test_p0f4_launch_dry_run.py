import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from p0f4_launch_dry_run import (
    SOURCE_PINS,
    launch_dry_run,
    qualify_host,
    require_source,
)
from p0f4_offline_policy import PolicyRejected

ROOT = Path(os.environ.get("P0F4_REFERENCE", Path(__file__).resolve().parents[1]))


class DryRunTests(unittest.TestCase):
    def test_keeps_exact_tested_source_bytes(self):
        self.assertEqual(require_source(ROOT), len(SOURCE_PINS))
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp)
            for name in SOURCE_PINS:
                target = copy / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            first = copy / next(iter(SOURCE_PINS))
            first.write_bytes(first.read_bytes() + b"\n")
            with self.assertRaisesRegex(PolicyRejected, "DRY_SOURCE_PIN"):
                require_source(copy)
            first.unlink()
            first.symlink_to(ROOT / next(iter(SOURCE_PINS)))
            with self.assertRaisesRegex(PolicyRejected, "DRY_SOURCE_PATH"):
                require_source(copy)

    def test_target_must_not_already_exist_or_be_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "work"
            target.mkdir()
            with self.assertRaisesRegex(PolicyRejected, "DRY_WORK_TARGET"):
                qualify_host(target)
            target.rmdir()
            target.symlink_to(Path(temp) / "missing")
            with self.assertRaisesRegex(PolicyRejected, "DRY_WORK_TARGET"):
                qualify_host(target)

    def test_linux_host_peer_is_actually_measured_and_cleaned(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "work"
            result = qualify_host(target)
            self.assertTrue(result["linux_local_peer_verified"])
            self.assertGreater(result["disk_free_bytes"], 0)
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_dry_run_cannot_arm_any_action(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "work"
            host = {"linux_local_peer_verified": True, "disk_free_bytes": 9_000_000_000}
            with (
                patch("p0f4_launch_dry_run.qualify_host", return_value=host),
                patch(
                    "p0f4_launch_dry_run.check_preflight", return_value={"test": "stub"}
                ) as verify,
            ):
                result = launch_dry_run(ROOT, target, b"f3", b"f4")
            verify.assert_called_once_with(
                b"f3", b"f4", disk_free_bytes=host["disk_free_bytes"]
            )
            self.assertEqual(result["status"], "DRY_RUN_ONLY_NOT_ARMED")
            self.assertEqual(result["attempts_started"], 0)
            for name in ("launch_authorized", "live_30m_approved", "orders_enabled"):
                self.assertIs(result[name], False)
            self.assertFalse(target.exists())
