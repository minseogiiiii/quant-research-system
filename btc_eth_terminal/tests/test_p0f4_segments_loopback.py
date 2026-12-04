"""Seven reconnects through the real HTTP/SSE gateway, synthetic books only."""

import threading
import time
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from p0f3_http_sse import GatewayWitness, digest, frame, verify_http_version
from p0f4_offline_policy import NS, WINDOW_SLOTS, PolicyRejected
from p0f4_segment_ledger import verify_segments
from v35_replay_service import StateRejected
from v36_live_engine import SAMPLE_MS, LiveMarketEngine
from v36_live_gateway import MAX_STREAM_SECONDS, server_for_live

PRODUCTS = ("BTC-USD", "ETH-USD")


class ReplayFixture:
    def __init__(self, engine=None):
        self.engine = (
            engine
            if engine is not None
            else LiveMarketEngine(mode="ARCHIVE_SIMULATION")
        )
        self.witness = GatewayWitness(fixture=True)
        self.receiver_ms = 0
        with self.engine._cv:
            self.engine._new_connection(0)
            self.engine.status = "HEALTHY"
            self.engine.snapshots = set(PRODUCTS)
            for product in PRODUCTS:
                self.engine.books[product].apply(
                    "snapshot",
                    [
                        {
                            "side": side,
                            "price_level": str(start + i),
                            "new_quantity": "1",
                        }
                        for side, start in (("bid", 100), ("offer", 120))
                        for i in range(10)
                    ],
                )

    def publish(self):
        self.receiver_ms += SAMPLE_MS
        with self.engine._cv:
            for product in PRODUCTS:
                self.engine.last_l2[product] = (
                    self.receiver_ms,
                    self.engine.version + 1,
                    "a" * 64,
                    self.receiver_ms,
                )
                self.engine._publish(product, self.receiver_ms, self.engine.version + 1)
            self.witness.observe(self.engine)

    def endpoints(self):
        with self.engine._cv:
            return {p: self.engine.rows[p][-1]["state_version"] for p in PRODUCTS}


class SegmentsLoopbackTests(unittest.TestCase):
    def pin_frame(self, witness, opener, response, product, session, expected):
        kind, cursor, row, count = frame(response)
        self.assertEqual(kind, expected)
        v = witness.validate_row(product, session, row, cursor)
        route = "/api/v36/state?" + urlencode(
            {
                "product": product,
                "session": session,
                "version": v,
            }
        )
        code, body = witness.get(opener, route)
        verify_http_version(code, body, row, product, session)
        return (v, digest(row)), (v, digest(body["state"])), count

    def drain(self, server):
        deadline = time.monotonic() + 2
        while (
            server.metrics()["active_sse_connections"] and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        return server.metrics()["active_sse_connections"]

    def take_window(self, index, fixture, server, opener, clock):
        witness = fixture.witness
        clock.tick += 1
        fixture.publish()
        opened = fixture.endpoints()
        code, before = witness.get(opener, "/api/v36/health")
        self.assertEqual(code, 200)
        session = before["session_id"]
        observed = {}
        with ExitStack() as stack:
            for product in PRODUCTS:
                path = "/api/v36/stream?" + urlencode({"product": product})
                resp = stack.enter_context(opener.open(witness.base + path, timeout=4))
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get_content_type(), "text/event-stream")
                kind, cursor, hello, n = frame(resp)
                self.assertEqual((kind, cursor), ("source", None))
                self.assertEqual(hello["mode"], "ARCHIVE_SIMULATION")
                self.assertEqual(hello["session_id"], session)
                self.assertEqual(hello["product"], product)
                self.assertIs(hello["trading_enabled"], False)
                self.assertIs(hello["execution_authorized"], False)
                sse, http, size = self.pin_frame(
                    witness,
                    opener,
                    resp,
                    product,
                    session,
                    "snapshot",
                )
                observed[product] = {
                    "response": resp,
                    "sse": [sse],
                    "http": [http],
                    "sse_bytes": n + size,
                }
            for _ in range(2):
                fixture.publish()
                for product, row in observed.items():
                    sse, http, n = self.pin_frame(
                        witness,
                        opener,
                        row["response"],
                        product,
                        session,
                        "state",
                    )
                    row["sse"].append(sse)
                    row["http"].append(http)
                    row["sse_bytes"] += n
            closed = fixture.endpoints()
            # Explicit fixture clock, not claimed production wall-time evidence.
            # No change to MAX_STREAM_SECONDS or other transport constants.
            clock.tick += MAX_STREAM_SECONDS + 1
            for product, row in observed.items():
                resp = row.pop("response")
                kind, cursor, end, n = frame(resp)
                if kind == "heartbeat":
                    self.assertIsNone(cursor)
                    self.assertEqual(end["session_id"], session)
                    self.assertEqual(end["last_state_version"], closed[product])
                    self.assertIs(end["trading_enabled"], False)
                    row["sse_bytes"] += n
                    kind, cursor, end, n = frame(resp)
                self.assertEqual((kind, cursor), ("stream_rotation", None))
                self.assertEqual(end["reason"], "BOUNDED_CONNECTION_LIFETIME")
                self.assertEqual(end["session_id"], session)
                self.assertEqual(end["after"], closed[product])
                self.assertEqual(resp.read(1), b"")
                row["sse_bytes"] += n
                row["open_version"], row["close_version"] = (
                    opened[product],
                    closed[product],
                )
                row["published"] = [
                    (v, h)
                    for v, h in witness.published[product]
                    if opened[product] <= v <= closed[product]
                ]
        code, after = witness.get(opener, "/api/v36/health")
        self.assertEqual(code, 200)
        offset, duration = WINDOW_SLOTS[index]
        return {
            "index": index,
            "session_before": session,
            "session_after": after["session_id"],
            "source_healthy_before": before["status"] == "HEALTHY",
            "source_healthy_after": after["status"] == "HEALTHY",
            "orders_enabled": before["trading_enabled"] or after["trading_enabled"],
            "opened_ns": offset * NS,
            "closed_ns": (offset + duration) * NS,
            "drained_ns": (offset + duration + 1) * NS,
            "active_streams_after": self.drain(server),
            "products": observed,
        }

    def test_native_fixture_lease_uses_real_socket_eof_and_releases_slot(self):
        fixture = ReplayFixture()
        fixture.publish()
        engine = fixture.engine
        server = server_for_live(engine, fixture_stream_seconds=1)
        runner = threading.Thread(target=server.serve_forever, daemon=True)
        runner.start()
        fixture.witness.base = f"http://127.0.0.1:{server.server_address[1]}"
        opener = build_opener(ProxyHandler({}))
        try:
            code, metrics = fixture.witness.get(opener, "/api/v36/metrics")
            self.assertEqual(code, 200)
            self.assertEqual(metrics["max_stream_seconds"], 1)
            start = time.monotonic()
            with opener.open(
                fixture.witness.base + "/api/v36/stream?product=BTC-USD", timeout=3
            ) as response:
                self.assertEqual(frame(response)[0], "source")
                self.assertEqual(frame(response)[0], "snapshot")
                kind, cursor, data, _ = frame(response)
                self.assertEqual((kind, cursor), ("stream_rotation", None))
                self.assertEqual(data["reason"], "BOUNDED_CONNECTION_LIFETIME")
                self.assertEqual(response.read(1), b"")
            elapsed = time.monotonic() - start
            self.assertGreaterEqual(elapsed, 1)
            self.assertLess(elapsed, 3)
            self.assertEqual(self.drain(server), 0)
            self.assertEqual(server.metrics()["sse_completed"], 1)
            self.assertEqual(server.metrics()["sse_aborted"], 0)
        finally:
            server.shutdown()
            server.server_close()
            runner.join(timeout=3)

    def test_nondefault_stream_lease_is_local_fixture_only(self):
        fixture = LiveMarketEngine(mode="ARCHIVE_SIMULATION")
        for candidate in (True, 0, 6, 2.5, "3"):
            with (
                self.subTest(candidate=candidate),
                self.assertRaisesRegex(StateRejected, "FIXTURE_STREAM_LIMIT_ONLY"),
            ):
                server_for_live(fixture, fixture_stream_seconds=candidate)
        live = LiveMarketEngine(
            mode="LIVE_SOURCE",
            collector_runtime_verified=True,
            collector_script_sha256="f" * 64,
        )
        with self.assertRaisesRegex(StateRejected, "FIXTURE_STREAM_LIMIT_ONLY"):
            server_for_live(live, fixture_stream_seconds=3)
        with self.assertRaisesRegex(StateRejected, "FIXTURE_LEASE_CALLBACK_ONLY"):
            server_for_live(live, fixture_lease_claim=lambda *_: 1)
        with self.assertRaisesRegex(StateRejected, "FIXTURE_LEASE_CALLBACK_ONLY"):
            server_for_live(
                fixture, fixture_stream_seconds=1, fixture_lease_claim=lambda *_: 1
            )
        for engine in (fixture, live):
            with server_for_live(engine) as server:
                self.assertEqual(server.stream_seconds, MAX_STREAM_SECONDS)

    def test_on_wire_fixture_lease_rejection_precedes_http_200(self):
        fixture = ReplayFixture()
        fixture.publish()
        checked = []

        def refuse(product, session, now_ns, version):
            checked.append((product, session, now_ns, version))
            raise StateRejected("FIXTURE_LEASE_REFUSED")

        server = server_for_live(fixture.engine, fixture_lease_claim=refuse)
        runner = threading.Thread(target=server.serve_forever, daemon=True)
        runner.start()
        fixture.witness.base = f"http://127.0.0.1:{server.server_address[1]}"
        opener = build_opener(ProxyHandler({}))
        try:
            status, body = fixture.witness.get(
                opener, "/api/v36/stream?product=BTC-USD"
            )
            self.assertEqual((status, body["error"]), (400, "FIXTURE_LEASE_REFUSED"))
            ((product, session, now_ns, version),) = checked
            self.assertEqual(product, "BTC-USD")
            self.assertEqual(session, fixture.engine.session_id)
            self.assertGreater(now_ns, 0)
            self.assertEqual(version, fixture.endpoints()["BTC-USD"])
            self.assertEqual(self.drain(server), 0)
            self.assertEqual(server.metrics()["sse_started"], 0)
        finally:
            server.shutdown()
            server.server_close()
            runner.join(timeout=3)

    def test_seven_dual_product_socket_windows_and_post_source_revocation(self):
        fixture = ReplayFixture()
        clock = SimpleNamespace(tick=0, monotonic=lambda: clock.tick)
        engine = fixture.engine
        server = server_for_live(engine, host="127.0.0.1", port=0)
        runner = threading.Thread(target=server.serve_forever, daemon=True)
        runner.start()
        fixture.witness.base = f"http://127.0.0.1:{server.server_address[1]}"
        opener = build_opener(ProxyHandler({}))
        try:
            with patch("v36_live_gateway.time", clock):
                observed = [
                    self.take_window(i, fixture, server, opener, clock)
                    for i in range(len(WINDOW_SLOTS))
                ]
            receipt = verify_segments(observed)
            self.assertEqual(
                receipt["matched_receipts"], {"BTC-USD": 21, "ETH-USD": 21}
            )
            self.assertFalse(receipt["continuous_sse_verified"])
            self.assertFalse(receipt["live_30m_approved"])
            self.assertEqual(server.metrics()["sse_completed"], 14)
            self.assertEqual(server.metrics()["sse_aborted"], 0)
            # Material mismatch on an existing wire receipt is fail-closed.
            row = observed[-1]["products"]["BTC-USD"]["http"]
            row[1] = (row[1][0], "b" * 64)
            with self.assertRaisesRegex(PolicyRejected, "SEGMENT_EXACT_PARITY"):
                verify_segments(observed)
            engine.stopped()
            for product in PRODUCTS:
                query = urlencode({"product": product})
                self.assertEqual(
                    fixture.witness.get(opener, "/api/v36/snapshot?" + query)[0],
                    503,
                )
                session = observed[-1]["session_after"]
                v = observed[-1]["products"][product]["close_version"]
                route = "/api/v36/state?" + query + f"&session={session}&version={v}"
                self.assertEqual(fixture.witness.get(opener, route)[0], 409)
                cursor = {"Last-Event-ID": f"v36:{session}:{product}:{v}"}
                self.assertEqual(
                    fixture.witness.get(opener, "/api/v36/stream?" + query, cursor)[0],
                    409,
                )
        finally:
            engine.stopped()
            server.shutdown()
            server.server_close()
            runner.join(3)
        self.assertFalse(runner.is_alive())
