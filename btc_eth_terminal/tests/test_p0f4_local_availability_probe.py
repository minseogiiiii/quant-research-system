"""Run on loopback only; all packets originate in repository fixtures."""

import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from p0f4_local_availability_probe import OfflinePublicationClock, probe
from test_v36_ci_synthetic_admission import boot
from v36_live_gateway import server_for_live


class AvailabilityProbeTests(unittest.TestCase):
    def setUp(self):
        self.engine = OfflinePublicationClock()
        _, packets = boot()
        for packet in packets:
            self.engine.consume(packet)

    def test_both_products_need_sse_and_exact_http_receipts(self):
        server = server_for_live(self.engine, host="127.0.0.1", port=0)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 4)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(self.engine.transport_lost, "TEST_CLEANUP")
        for product in ("BTC-USD", "ETH-USD"):
            r = probe(server.server_address[1], self.engine, product)
            self.assertEqual(r["product"], product)
            self.assertGreaterEqual(r["sse_observation_upper_from_lock_marker_ns"], 0)
            self.assertGreaterEqual(
                r["http_observation_upper_from_lock_marker_ns"],
                r["sse_observation_upper_from_lock_marker_ns"],
            )
            self.assertFalse(r["actual_feature_compute_availability_verified"])
            self.assertFalse(r["orders_enabled"])
        self.engine.transport_lost("OFFLINE_FAULT")
        with self.assertRaises(HTTPError) as cm:
            probe(server.server_address[1], self.engine, "BTC-USD")
        self.assertIn(cm.exception.code, (409, 503))
        cm.exception.close()

    def test_wrong_bytes_reversed_clock_and_revoked_session_cannot_produce_receipt(
        self,
    ):
        row = self.engine.snapshot("ETH-USD")["state"]
        now = time.monotonic_ns()
        good = {"sse_complete_ns": now, "http_start_ns": now, "http_complete_ns": now}
        with self.assertRaisesRegex(ValueError, "EXACT_ROW"):
            self.engine.bracket(row | {"source_age_ms": -1}, **good)
        with self.assertRaisesRegex(ValueError, "CLOCK_ORDER"):
            self.engine.bracket(row, **(good | {"http_complete_ns": now - 1}))
        self.engine.transport_lost("OFFLINE_FAULT")
        with self.assertRaisesRegex(ValueError, "SESSION"):
            self.engine.bracket(row, **good)

    def test_mark_capacity_failure_revokes_the_fixture_session(self):
        engine = OfflinePublicationClock()
        _, packets = boot()
        for packet in packets[:-1]:
            engine.consume(packet)
        with (
            patch("p0f4_local_availability_probe.MAX_OBSERVED_VERSIONS", 1),
            self.assertRaisesRegex(ValueError, "MARK_BOUND"),
        ):
            engine.consume(packets[-1])
        self.assertIsNone(engine.snapshot("BTC-USD")["state"])
        self.assertIsNone(engine.snapshot("ETH-USD")["state"])
