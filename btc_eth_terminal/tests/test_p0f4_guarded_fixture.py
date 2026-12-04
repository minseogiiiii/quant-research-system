import json
import socket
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
        bridge = receipt["process"]["fixture_producer_clock"]
        self.assertGreaterEqual(
            bridge["last_lower_ns"] - bridge["ready_lower_ns"], 15 * 10**9
        )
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

    def test_live_fixture_tap_eof_stops_and_reaps_before_seal(self):
        class CloseReader:
            def start(self, engine):
                self.closed = False

            def observe(self, engine):
                if not self.closed and engine.status == "HEALTHY":
                    self.closed = True
                    tap.client.shutdown(socket.SHUT_RD)

        transport = CloseReader()
        with (
            tempfile.TemporaryDirectory() as work,
            InspectedTap(transport=transport) as tap,
        ):
            root = Path(work).resolve() / "work"
            with self.assertRaisesRegex(TapRejected, "F4_EARLY_EOF"):
                capture(root, fixture=True, observer=tap, f4_fixture_guard=True)
            self.assertTrue(transport.closed)
            self.assertTrue(tap.failure_seen_at_checkpoint)
            self.assertIsNone(tap.result)
            self.assertFalse(proc_session(tap.pid))
            self.assertFalse((root / ".p0f4-producer-seal").exists())

    def test_seal_fields_fail_closed_before_post_run_assessment(self):
        ns = 10**9
        good = {
            "ready_ns": str(ns),
            "sealed_ns": str(17 * ns),
            "duration": 15,
            "messages": 5,
            "line_bytes": 99,
        }
        tap = GuardedTap()
        with tempfile.TemporaryDirectory() as work:
            tap.work = Path(work)
            marker = tap.work / ".p0f4-producer-seal"
            with self.assertRaisesRegex(TapRejected, "F4_EARLY_EOF"):
                tap.on_eof(5, 99)
            for delta, reason in (
                ({"duration": True}, "F4_SEAL_FIELDS"),
                ({"duration": 1800}, "F4_SEAL_FIELDS"),
                ({"messages": 4}, "F4_SEAL_FIELDS"),
                ({"line_bytes": 98}, "F4_SEAL_FIELDS"),
                ({"sealed_ns": str(16 * ns - 1)}, "F4_SEAL_DURATION"),
                ({"sealed_ns": str(42 * ns)}, "F4_SEAL_DURATION"),
            ):
                marker.write_text(json.dumps(good | delta))
                with (
                    self.subTest(delta=delta),
                    self.assertRaisesRegex(TapRejected, reason),
                ):
                    tap.on_eof(5, 99)
                self.assertIsNone(tap.producer_clock)
            marker.write_text(json.dumps(good))
            tap.on_eof(5, 99)
            self.assertEqual(tap.producer_clock["sealed_ns"], 17 * ns)

    def test_checkpoint_rejects_known_fault_and_accepts_pending_setup(self):
        tap = GuardedTap()
        tap.checkpoint()
        tap.failure = "STREAM_BOUND"
        with self.assertRaisesRegex(TapRejected, "STREAM_BOUND"):
            tap.checkpoint()


if __name__ == "__main__":
    unittest.main()
