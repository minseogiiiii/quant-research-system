"""Offline wire-level acceptance checks for the P0-F3 parity witness."""

import json
import unittest
from collections import deque
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from v36_live_engine import LiveMarketEngine
from v36_live_gateway import server_for_live

SESSION = "a" * 32
PRODUCTS = ("BTC-USD", "ETH-USD")


class VersionedWireCheckpoint(unittest.TestCase):
    def setUp(self):
        self.engine = LiveMarketEngine(mode="ARCHIVE_SIMULATION")
        with self.engine._cv:
            self.engine.status = "HEALTHY"
            self.engine.session_id = SESSION
            self.engine.version = 2
            for version, product in enumerate(PRODUCTS, 1):
                self.engine.rows[product] = deque(
                    [self.row(product, version)], maxlen=256
                )
        server = server_for_live(self.engine)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 4)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.origin = f"http://127.0.0.1:{server.server_address[1]}"

    @staticmethod
    def row(product, version):
        return {
            "session_id": SESSION, "state_version": version, "product": product,
            "best_bid": str(100 + version),
        }

    def request(self, path, product, cursor=None, **query):
        headers = {"Last-Event-ID": cursor} if cursor else {}
        url = f"{self.origin}/api/v36/{path}?{urlencode({'product': product, **query})}"
        return urlopen(Request(url, headers=headers), timeout=3)

    def event(self, response):
        fields = {}
        for _ in range(8):
            line = response.readline(200_001)
            self.assertTrue(line.endswith(b"\n"), "truncated SSE frame")
            if line == b"\n":
                return fields.get("id"), fields["event"], json.loads(fields["data"])
            key, value = line.decode().rstrip("\n").split(": ", 1)
            self.assertNotIn(key, fields)
            fields[key] = value
        self.fail("unterminated SSE frame")

    def test_both_products_reconcile_by_cursor_after_newer_state(self):
        for product in PRODUCTS:
            with self.subTest(product=product), self.request("stream", product) as stream:
                _, kind, hello = self.event(stream)
                self.assertEqual(kind, "source")
                self.assertEqual(hello["mode"], "ARCHIVE_SIMULATION")
                self.assertIs(hello["execution_authorized"], False)
                cursor, kind, state = self.event(stream)
                self.assertEqual(kind, "snapshot")
                version = state["state_version"]
                self.assertEqual(cursor, f"v36:{SESSION}:{product}:{version}")
                with self.engine._cv:
                    self.engine.version += 1
                    self.engine.rows[product].append(self.row(product, self.engine.version))
                    self.engine._cv.notify_all()
                with self.request("snapshot", product) as latest:
                    self.assertNotEqual(json.load(latest)["state"], state)
                with self.request("state", product, session=SESSION, version=version) as pin:
                    self.assertEqual(json.load(pin)["state"], state)

    def test_cursor_cannot_cross_products(self):
        with self.assertRaises(HTTPError) as caught:
            self.request("stream", "ETH-USD", cursor=f"v36:{SESSION}:BTC-USD:1")
        with caught.exception as response:
            self.assertEqual(response.code, 409)
            self.assertIsNone(json.load(response).get("state"))

    def test_stopped_source_revokes_http_and_sse_quotes(self):
        product = "BTC-USD"
        with self.request("stream", product) as stream:
            self.event(stream)
            cursor, _, row = self.event(stream)
            self.engine.stopped()
            _, kind, body = self.event(stream)
            self.assertEqual(kind, "resync_required")
            self.assertNotIn("state", body)
        queries = (
            ("snapshot", None, {}, 503),
            ("state", None, {"session": SESSION, "version": row["state_version"]}, 409),
            ("stream", cursor, {}, 409),
        )
        for route, last, query, code in queries:
            with self.subTest(route=route), self.assertRaises(HTTPError) as caught:
                self.request(route, product, cursor=last, **query)
            with caught.exception as response:
                self.assertEqual(response.code, code)
                self.assertIsNone(json.load(response).get("state"))
