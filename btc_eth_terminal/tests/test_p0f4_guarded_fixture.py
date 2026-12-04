import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from p0f2_live_observer import TapRejected
from p0f3_http_sse import GatewayWitness
from p0f4_guarded_fixture import GuardedTap, run_guarded_fixture
from p0f4_process_guard import ProcessGuard, proc_session
from p0f_public_180s import capture


class InspectedTap(GuardedTap):
    def start(self, pid):
        self.pid = pid
        self.failure_seen_at_checkpoint = False
        super().start(pid)

    def checkpoint(self):
        if self.failure is not None:
            self.failure_seen_at_checkpoint = True
        super().checkpoint()


class GuardedFixtureTests(unittest.TestCase):
    def test_existing_collector_socket_gateway_and_replay_in_one_run(self):
        with tempfile.TemporaryDirectory() as work:
            receipt = run_guarded_fixture(Path(work).resolve() / "work")
        self.assertTrue(receipt["fixture_guarded_parity"])
        self.assertTrue(receipt["archive"]["tap_archive_byte_parity"])
        self.assertTrue(receipt["source"]["witness"]["three_replay_parity"])
        self.assertTrue(receipt["transport"]["publication_ledger_parity"])
        self.assertTrue(receipt["transport"]["eof_revocation_verified"])
        self.assertTrue(
            receipt["process"]["fixture_process_witness"]["session_empty_after_wait"]
        )
        self.assertFalse(receipt["seven_windows_verified"])
        self.assertFalse(receipt["live_30m_approved"])
        self.assertFalse(receipt["orders_enabled"])

    def test_oversized_tap_run_is_halted_and_session_reaped(self):
        closes = []

        class InspectGuard(ProcessGuard):
            def close(self):
                super().close()
                closes.append((self.child.returncode, self.reaped))

        def observe_failure(guarded_tap):
            # Returning a prefix or finishing normally must not bypass the
            # relevant fault: prove failure is seen on a running monitor tick.
            self.assertTrue(guarded_tap.failure_seen_at_checkpoint)
            self.assertFalse(proc_session(guarded_tap.pid))

        with (
            tempfile.TemporaryDirectory() as work,
            GatewayWitness(fixture=True) as gateway,
            InspectedTap(transport=gateway) as tap,
            patch("p0f_public_180s.ProcessGuard", InspectGuard),
            patch("p0f2_live_observer.MAX_BYTES", 1),
        ):
            with self.assertRaisesRegex(TapRejected, "STREAM_BOUND"):
                capture(
                    Path(work).resolve() / "work",
                    fixture=True,
                    observer=tap,
                    f4_fixture_guard=True,
                )
            observe_failure(tap)
            self.assertIsNone(tap.result)
            self.assertEqual(len(closes), 1)
            self.assertIsNotNone(closes[0][0])
            self.assertTrue(closes[0][1])
            self.assertIsNotNone(gateway.server)
        self.assertFalse(gateway.runner.is_alive())
        self.assertFalse(tap.thread.is_alive())

    def test_checkpoint_rejects_known_fault_and_accepts_pending_setup(self):
        tap = GuardedTap()
        tap.checkpoint()
        tap.failure = "STREAM_BOUND"
        with self.assertRaisesRegex(TapRejected, "STREAM_BOUND"):
            tap.checkpoint()


if __name__ == "__main__":
    unittest.main()
