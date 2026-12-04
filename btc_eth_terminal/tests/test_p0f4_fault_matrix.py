"""Fault-injected synthetic collector/TAP tests, with no external data or retry."""

import json
import os
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from p0f2_live_observer import TapRejected
from p0f4_failure_diagnostics import EntryFailure
from p0f4_guarded_fixture import GuardedTap
from p0f4_process_guard import ProcessGuard, proc_session
from p0f_public_180s import capture

REAL_POPEN = subprocess.Popen
CASES = {
    "typed_source_gap": "P0F2_SOURCE_GAP",
    "eth_only_stale": "P0F2_STATE_AGE",
    "early_tap_eof": "P0F2_F4_EARLY_EOF",
    "tap_byte_overrun": "P0F2_STREAM_BOUND",
}


class FaultTransport:
    def __init__(self, work, case):
        self.work, self.case = work, case
        self.armed = False

    def start(self, engine):
        pass

    def observe(self, engine):
        if self.armed or engine.status != "HEALTHY":
            return
        self.armed = True
        if self.case == "early_tap_eof":
            self.tap.client.shutdown(socket.SHUT_RD)
        elif self.case in ("typed_source_gap", "eth_only_stale"):
            (self.work / "inject_fault").touch()


class FaultMatrixTests(unittest.TestCase):
    def case(self, work, case, expected):
        marker = {"guard_reaped": False}
        transport = FaultTransport(work, case)
        fixture_fault = {
            "typed_source_gap": "sequence",
            "eth_only_stale": "eth_stale",
        }.get(case)

        class TrackedTap(GuardedTap):
            def start(self, pid):
                marker["pid"] = pid
                super().start(pid)

        class TrackedGuard(ProcessGuard):
            def close(self):
                super().close()
                marker["guard_reaped"] = self.reaped

        def popen(*args, **kwargs):
            if fixture_fault:
                env = kwargs["env"]
                if env["SOAK_TEST_FIXTURE"] != "1":
                    raise AssertionError("FAULT_ONLY_IN_SYNTHETIC_FIXTURE")
                kwargs["env"] = env | {"Q292_SYNTHETIC_FAULT": fixture_fault}
            return REAL_POPEN(*args, **kwargs)

        started = time.monotonic_ns()
        with (
            TrackedTap(transport=transport) as tap,
            patch("p0f_public_180s.ProcessGuard", TrackedGuard),
            patch("p0f_public_180s.subprocess.Popen", popen),
        ):
            transport.tap = tap
            kwargs = {"fixture": True, "observer": tap, "f4_fixture_guard": True}
            with self.assertRaisesRegex(TapRejected, expected) as raised:
                if case == "tap_byte_overrun":
                    with patch("p0f2_live_observer.MAX_BYTES", 1):
                        capture(work, **kwargs)
                else:
                    capture(work, **kwargs)
            self.assertIsNone(tap.result)
        report = EntryFailure("receiver_monitor", raised.exception, work).diagnostic
        self.assertTrue(marker["guard_reaped"])
        self.assertFalse(proc_session(marker["pid"]))
        self.assertIn(expected, report["codes"])
        if case != "tap_byte_overrun":
            self.assertTrue(transport.armed)
        elapsed_ns = time.monotonic_ns() - started
        self.assertLess(elapsed_ns, 15 * 10**9)
        return {
            "case": case,
            "reaped": True,
            "duration_ns": elapsed_ns,
            "diagnostic": report,
            "market_data_collected": False,
        }

    def test_actual_fault_matrix(self):
        results = []
        for case, expected in CASES.items():
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                results.append(self.case(Path(tmp).resolve() / "work", case, expected))
        self.assertEqual(len(results), len(CASES))
        report = {
            "schema": "p0f4_offline_fault_matrix_v1",
            "synthetic": True,
            "live_retry_allowed": False,
            "orders_enabled": False,
            "faults": results,
        }
        target = os.environ.get("P0F4_FAULT_MATRIX")
        if target:
            report |= {
                "source_sha": os.environ["GITHUB_SHA"],
                "run_id": int(os.environ["GITHUB_RUN_ID"]),
            }
            with Path(target).open("x", encoding="utf-8") as out:
                json.dump(report, out, sort_keys=True)
        print("P0F4_FAULT_MATRIX", json.dumps(report, sort_keys=True), flush=True)
