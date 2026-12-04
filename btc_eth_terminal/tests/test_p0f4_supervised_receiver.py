"""Actual producer entry probes; all cases refuse before any Coinbase socket."""

import json
import os
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

from p0f4_receiver_scope import reserve_receiver_scope
from p0f_public_180s import COLLECTOR
from test_p0f4_receiver_scope import PIN, make_reservation


def invoke(work, **changes):
    reservation = make_reservation()
    ledger = work.parent / "ledger"
    ledger.mkdir(mode=0o700)
    raw = reserve_receiver_scope(
        ledger, reservation, reservation.envelope, runtime_receipt_sha=PIN
    )
    reader, writer = os.pipe()
    try:
        with os.fdopen(writer, "wb") as stream:
            stream.write(raw)
        env = {
            "PATH": os.environ["PATH"],
            "P0E_QUARANTINE_CANDIDATE": "1",
            "P0F4_QUALIFICATION_MODE": "supervised-1800-v1",
            "P0F4_SCOPE_PIPE_FD": str(reader),
            "SOAK_TEST_FIXTURE": "0",
            "SOAK_DURATION_SECONDS": "1800",
            "SOAK_RAW_BUDGET_BYTES": "500000000",
            "SOAK_ARCHIVE_BUDGET_BYTES": "500000000",
            "V36_LIVE_TAP_SOCKET": str(work / "tap.sock"),
        }
        env.update(changes)
        return subprocess.run(
            ["node", str(COLLECTOR)],
            cwd=work,
            env=env,
            pass_fds=(reader,),
            capture_output=True,
            text=True,
            timeout=9,
            check=False,
        )
    finally:
        os.close(reader)


class ReceiverEntryTests(unittest.TestCase):
    def test_scoped_native_producer_requires_private_socket_before_archiving(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve() / "work"
            work.mkdir(mode=0o700)
            result = invoke(work)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("P0F4_PUBLIC_TAP_REQUIRED", result.stderr)
            self.assertFalse((work / "soak_evidence").exists())

    def test_refuses_duration_budget_and_legacy_mode_drift(self):
        for patch, reason in (
            ({"SOAK_DURATION_SECONDS": "1799"}, "P0F4_PUBLIC_FIXED_SCOPE"),
            ({"SOAK_DURATION_SECONDS": "18000"}, "P0F4_PUBLIC_FIXED_SCOPE"),
            ({"SOAK_RAW_BUDGET_BYTES": "500000001"}, "P0F4_PUBLIC_FIXED_SCOPE"),
            ({"P0F4_SCOPE_PIPE_FD": ""}, "P0F4_PUBLIC_SUPERVISOR_REQUIRED"),
            ({"P0E_REAL_PREFLIGHT": "1"}, "P0F4_PUBLIC_SUPERVISOR_REQUIRED"),
            ({"NODE_OPTIONS": "--no-warnings"}, "P0F4_PUBLIC_SUPERVISOR_REQUIRED"),
            ({"SOAK_TEST_FIXTURE": "1"}, "P0F4_PUBLIC_SUPERVISOR_REQUIRED"),
        ):
            with self.subTest(patch=patch), tempfile.TemporaryDirectory() as folder:
                work = Path(folder).resolve() / "work"
                work.mkdir(mode=0o700)
                result = invoke(work, **patch)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertFalse((work / "soak_evidence").exists())

    def test_stale_local_socket_seals_empty_and_never_reconnects(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve() / "work"
            work.mkdir(mode=0o700)
            endpoint = work / "tap.sock"
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.bind(str(endpoint))
                endpoint.chmod(0o600)
            result = invoke(work)
            self.assertEqual(result.returncode, 2, result.stderr)
            (manifest,) = (work / "soak_evidence").glob("*/manifest.json")
            doc = json.loads(manifest.read_bytes())
            self.assertEqual(doc["finish_reason"], "P0F4_FIRST_SOURCE_FAULT")
            self.assertEqual(doc["required_duration_seconds"], 1800)
            self.assertEqual(doc["messages"], 0)
            self.assertEqual(doc["total_reconnects"], 0)
            self.assertFalse(doc["ready_for_research"])
            self.assertFalse(doc["orders_enabled"])
