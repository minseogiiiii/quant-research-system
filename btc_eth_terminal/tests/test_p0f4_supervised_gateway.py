"""Production-shaped timing tests, no market source or external network."""

import threading
import time
import unittest
from urllib.request import ProxyHandler, build_opener

from p0f3_http_sse import frame
from p0f4_offline_policy import NS, PolicyRejected
from p0f4_supervised_gateway import SupervisedGateway
from test_p0f4_segment_ledger import receipts
from test_p0f4_segments_loopback import ReplayFixture
from v35_replay_service import StateRejected
from v36_live_engine import LiveMarketEngine
from v36_live_gateway import server_for_live

SESSION = "a" * 32
READY = 12 * NS


def health():
    return {
        "mode": "LIVE_SOURCE",
        "session_id": SESSION,
        "status": "HEALTHY",
        "live_feed": True,
        "connection_gaps": 0,
        "snapshots": ["BTC-USD", "ETH-USD"],
        "execution_authorized": False,
        "trading_enabled": False,
    }


class SupervisedGatewayTests(unittest.TestCase):
    def test_window_timeline_is_native_ready_relative_and_preserves_durations(self):
        g = SupervisedGateway()
        g.schedule, ledger = g.make_schedule(health(), READY)
        self.assertEqual(g.duration_ns(0), 240 * NS)
        self.assertEqual(g.duration_ns(6), 120 * NS)
        self.assertEqual(
            g.schedule.slot(6), tuple(READY + t * NS for t in (1590, 1710, 1725))
        )
        g.schedule.reconcile_archive_ready(
            {
                "ready_lower_ns": READY,
                "ready_upper_ns": READY,
                "last_lower_ns": READY + 1800 * NS,
            }
        )
        with self.assertRaisesRegex(PolicyRejected, "SUPERVISED_WINDOW_CLOCK"):
            g.schedule.reconcile_archive_ready(
                {
                    "ready_lower_ns": READY,
                    "ready_upper_ns": READY,
                    "last_lower_ns": READY + 1700 * NS,
                }
            )
        for bad in (
            {"mode": "ARCHIVE_SIMULATION"},
            {"connection_gaps": 1},
            {"trading_enabled": True},
        ):
            with (
                self.subTest(bad=bad),
                self.assertRaisesRegex(PolicyRejected, "SUPERVISED_WINDOW_HEALTH"),
            ):
                g.make_schedule(health() | bad, READY)
        for w in receipts():
            for key in ("opened_ns", "closed_ns", "drained_ns"):
                w[key] += READY
            g.windows.append(w)
        witness = g.verify_windows()
        self.assertEqual(witness["planned_observation_seconds"], 1560)
        self.assertFalse(witness["live_30m_approved"])
        self.assertFalse(witness["fixture_wall_clock_verified"])
        with self.assertRaisesRegex(PolicyRejected, "LEASE_INCOMPLETE"):
            ledger.seal()

    def test_real_loopback_honors_an_absolute_deadline_without_source_io(self):
        # This manually fed engine has the native wire schema but no collector.
        engine = LiveMarketEngine(
            mode="LIVE_SOURCE",
            collector_runtime_verified=True,
            collector_script_sha256="a" * 64,
            clock_ms=lambda: 1000,
        )
        synth = ReplayFixture(engine)
        synth.publish()
        with engine._cv:
            engine.last_l2_ingest_mono = dict.fromkeys(
                engine.last_l2, time.monotonic_ns()
            )
        observed = []

        def internal_claim(product, session, created_ns, version):
            observed.append((product, session, created_ns, version))
            return created_ns + NS // 4

        server = server_for_live(engine, supervised_lease_claim=internal_claim)
        runner = threading.Thread(target=server.serve_forever, daemon=True)
        runner.start()
        origin = f"http://127.0.0.1:{server.server_address[1]}"
        opener = build_opener(ProxyHandler({}))
        try:
            started = time.monotonic_ns()
            with opener.open(
                origin + "/api/v36/stream?product=BTC-USD", timeout=3
            ) as stream:
                self.assertEqual(frame(stream)[0], "source")
                kind, _, snapshot, _ = frame(stream)
                self.assertEqual(kind, "snapshot")
                kind, cursor, rotated, _ = frame(stream)
                self.assertEqual((kind, cursor), ("stream_rotation", None))
                self.assertEqual(rotated["after"], snapshot["state_version"])
                self.assertEqual(stream.read(1), b"")
            self.assertGreaterEqual(time.monotonic_ns() - started, NS // 4)
            ((product, session, _, version),) = observed
            self.assertEqual(
                (product, session, version),
                (
                    "BTC-USD",
                    engine.session_id,
                    snapshot["state_version"],
                ),
            )
            self.assertEqual(server.metrics()["sse_completed"], 1)
        finally:
            server.shutdown()
            server.server_close()
            runner.join(timeout=3)

    def test_supervised_callback_cannot_be_installed_on_fixture(self):
        with self.assertRaisesRegex(StateRejected, "SUPERVISED_LEASE_CALLBACK_ONLY"):
            server_for_live(LiveMarketEngine(), supervised_lease_claim=lambda *_: 1)
