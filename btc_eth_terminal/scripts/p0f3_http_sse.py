"""P0-F3: existing loopback gateway, exact version and publication-ledger parity."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from independent_soak_replay import strict_json
from p0f2_live_observer import TapRejected, TapWitness, compare
from p0f_public_180s import assess, capture
from v36_live_gateway import server_for_live

PRODUCTS = ("BTC-USD", "ETH-USD")
MAX_FRAME = 200_000
MAX_ROWS = 4096
MAX_STREAM_BYTES = 128 * 1024**2


class GatewayRejected(ValueError):
    pass


def need(ok, reason):
    if not ok:
        raise GatewayRejected("P0F3_" + reason)


def digest(row):
    return hashlib.sha256(json.dumps(
        row, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()).hexdigest()


def frame(reader):
    fields = {}
    total = 0
    for _ in range(4):
        line = reader.readline(MAX_FRAME + 1)
        need(line and line.endswith(b"\n"), "SSE_TRUNCATED")
        total += len(line)
        need(total <= MAX_FRAME, "SSE_FRAME_BOUND")
        if line == b"\n":
            need(set(fields) in ({"event", "data"}, {"event", "id", "data"}),
                 "SSE_FIELDS")
            return fields["event"], fields.get("id"), strict_json(fields["data"]), total
        key, sep, value = line[:-1].partition(b": ")
        need(sep and key in (b"event", b"id", b"data"), "SSE_FIELD")
        key = key.decode()
        need(key not in fields, "SSE_DUPLICATE_FIELD")
        fields[key] = value.decode("utf-8")
    raise GatewayRejected("P0F3_SSE_FRAME_BOUND")


def ledger_match(published, received):
    need(bool(received), "EMPTY_RECEIPT")
    first = received[0][0]
    tail = [r for r in published if r[0] >= first]
    need(tail == received, "PUBLICATION_LEDGER_MISMATCH")


def verify_http_version(code, body, row, product, session):
    # The current v36 response has trading_enabled on its envelope and both
    # authority fields on its pinned state. Never infer permissions from 200.
    need(
        code == 200
        and body.get("schema") == "v36_version_pinned_state_v1"
        and body.get("product") == product
        and body.get("session_id") == session
        and body.get("trading_enabled") is False
        and body.get("execution_authorized", False) is False
        and body.get("state") == row
        and row.get("trading_enabled") is False
        and row.get("execution_authorized") is False,
        "HTTP_VERSION_PARITY",
    )


class GatewayWitness:
    def __init__(self, *, fixture):
        self.fixture = fixture
        self.mode = "ARCHIVE_SIMULATION" if fixture else "LIVE_SOURCE"
        self.stop = threading.Event()
        self.closing = threading.Event()
        self.lock = threading.Lock()
        self.server = self.runner = None
        self.clients = []
        self.failure = {}
        self.published = {p: [] for p in PRODUCTS}
        self.received = {p: [] for p in PRODUCTS}
        self.results = {}
        self.version = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stop.set()
        for t in self.clients:
            t.join(timeout=5)
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        if self.runner is not None:
            self.runner.join(timeout=3)
        need(not any(t.is_alive() for t in self.clients), "CLIENT_CLEANUP")
        need(self.runner is None or not self.runner.is_alive(), "SERVER_CLEANUP")

    def start(self, engine):
        self.server = server_for_live(engine, host="127.0.0.1", port=0)
        self.engine = engine
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.runner = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.runner.start()
        for p in PRODUCTS:
            t = threading.Thread(target=self.client, args=(p,), daemon=True)
            self.clients.append(t)
            t.start()

    def observe(self, engine):
        # Called on the single TAP thread after each original engine consume.
        with engine._cv:
            new = []
            for p in PRODUCTS:
                for row in reversed(engine.rows[p]):
                    if row["state_version"] <= self.version:
                        break
                    new.append((row["state_version"], p, digest(row)))
            new.sort()
            for v, p, h in new:
                need(v == self.version + 1, "PUBLICATION_VERSION_GAP")
                need(len(self.published[p]) < MAX_ROWS, "PUBLICATION_BOUND")
                self.published[p].append((v, h))
                self.version = v
            need(self.version == engine.version, "PUBLICATION_VERSION_COUNT")

    def get(self, opener, route, headers=None):
        try:
            with opener.open(Request(self.base + route, headers=headers or {}),
                             timeout=4) as response:
                body = response.read(MAX_FRAME + 1)
                need(len(body) <= MAX_FRAME, "HTTP_BODY_BOUND")
                return response.status, strict_json(body)
        except HTTPError as exc:
            with exc:
                body = exc.read(MAX_FRAME + 1)
                need(len(body) <= MAX_FRAME, "HTTP_ERROR_BOUND")
                return exc.code, strict_json(body)

    def validate_row(self, p, session, row, cursor):
        v = row["state_version"]
        need(
            type(v) is int and v > 0
            and row["product"] == p and row["session_id"] == session
            and row["mode"] == self.mode
            and row["live_feed"] is (not self.fixture)
            and row["trading_enabled"] is False
            and row["execution_authorized"] is False
            and row["connection_id"] == 0
            and cursor == f"v36:{session}:{p}:{v}",
            "ROW_IDENTITY",
        )
        return v

    def client(self, p):
        try:
            opener = build_opener(ProxyHandler({}))
            until = time.monotonic() + 15
            query = urlencode({"product": p})
            snap_route = "/api/v36/snapshot?" + query
            while not self.stop.is_set() and time.monotonic() < until:
                code, snapshot = self.get(opener, snap_route)
                if code == 200 and snapshot["state"] is not None:
                    break
                need(code == 503, "STARTUP_SNAPSHOT_STATUS")
                time.sleep(.1)
            else:
                raise GatewayRejected("P0F3_STARTUP_TIMEOUT")
            with opener.open(self.base + "/api/v36/stream?" + query,
                             timeout=4) as response:
                need(response.status == 200 and response.headers.get(
                    "Content-Type", "").startswith("text/event-stream"), "SSE_HTTP")
                kind, cursor, hello, total = frame(response)
                need(
                    kind == "source" and cursor is None and hello["product"] == p
                    and hello["mode"] == self.mode
                    and hello["trading_enabled"] is False
                    and hello["execution_authorized"] is False,
                    "SSE_HANDSHAKE",
                )
                session = hello["session_id"]
                first = last = None
                version = 0
                while not self.stop.is_set():
                    kind, cursor, row, n = frame(response)
                    total += n
                    need(total <= MAX_STREAM_BYTES, "STREAM_BOUND")
                    if kind == "resync_required":
                        need(
                            self.closing.is_set() and cursor is None
                            and row["session_id"] == session
                            and row["reason"] == "RESYNC_REQUIRED",
                            "UNEXPECTED_RESYNC",
                        )
                        break
                    if kind == "heartbeat":
                        need(cursor is None and row["session_id"] == session
                             and row["trading_enabled"] is False, "HEARTBEAT")
                        continue
                    need(kind == ("snapshot" if version == 0 else "state"),
                         "SSE_ORDER")
                    v = self.validate_row(p, session, row, cursor)
                    need(v > version, "SSE_VERSION")
                    code, state = self.get(opener, "/api/v36/state?" + urlencode({
                        "product": p, "session": session, "version": v,
                    }))
                    verify_http_version(code, state, row, p, session)
                    now = time.monotonic_ns()
                    if first is None:
                        first = now
                    last = now
                    with self.lock:
                        need(len(self.received[p]) < MAX_ROWS, "RECEIPT_BOUND")
                        self.received[p].append((v, digest(row)))
                    version = v
                else:
                    raise GatewayRejected("P0F3_CLIENT_STOPPED")
            code, body = self.get(opener, snap_route)
            need(code == 503 and body["state"] is None
                 and body["resync_required"] is True, "POST_EOF_SNAPSHOT")
            code, body = self.get(opener, "/api/v36/state?" + urlencode({
                "product": p, "session": session, "version": version,
            }))
            need(code == 409 and "RESYNC_REQUIRED" in body["error"],
                 "POST_EOF_VERSION")
            code, body = self.get(opener, "/api/v36/stream?" + query, {
                "Last-Event-ID": f"v36:{session}:{p}:{version}",
            })
            need(code == 409 and "RESYNC_REQUIRED" in body["error"],
                 "POST_EOF_CURSOR")
            with self.lock:
                self.results[p] = {
                    "matched_states": len(self.received[p]),
                    "observed_span_ns": last - first,
                    "first_version": self.received[p][0][0],
                    "last_version": version,
                    "stream_bytes": total,
                    "post_eof_snapshot_503": True,
                    "post_eof_version_409": True,
                    "post_eof_cursor_409": True,
                    "resync_received": True,
                }
        except Exception as exc:
            with self.lock:
                self.failure[p] = (
                    str(exc) if isinstance(exc, GatewayRejected)
                    else type(exc).__name__
                )

    def drain(self, engine):
        # EOF is known; bound the time to finish already published local rows.
        # No new quotes and no extension of source freshness policy.
        end = time.monotonic() + 1.25
        while time.monotonic() < end:
            with self.lock:
                need(not self.failure, "CLIENT_FAILURE")
                done = all(
                    self.received[p] and self.published[p]
                    and self.received[p][-1] == self.published[p][-1]
                    for p in PRODUCTS
                )
            if done:
                self.closing.set()
                return
            time.sleep(.01)
        raise GatewayRejected("P0F3_FINAL_DRAIN_TIMEOUT")

    def finish(self):
        for t in self.clients:
            t.join(timeout=6)
        need(not any(t.is_alive() for t in self.clients), "CLIENT_FINISH")
        need(not self.failure and set(self.results) == set(PRODUCTS), "CLIENT_RESULT")
        for p in PRODUCTS:
            ledger_match(self.published[p], self.received[p])
            r = self.results[p]
            need(
                r["matched_states"] >= (10 if self.fixture else 120)
                and r["observed_span_ns"] >= (10 if self.fixture else 170) * 10**9,
                "OBSERVATION_COVERAGE",
            )
        health = self.engine.health()
        need(health["q25_quote_buffers_scrubbed"] is True, "QUOTE_SCRUB")
        metrics = self.server.metrics()
        need(
            metrics["sse_started"] == 2
            and metrics["active_sse_connections"] == 0
            and metrics["resync_required"] >= 2
            and metrics["sse_aborted"] == 0
            and metrics["peak_connections"] <= metrics["max_clients"],
            "GATEWAY_METRICS",
        )
        return {
            "products": self.results, "publication_ledger_parity": True,
            "exact_http_version_parity": True, "eof_revocation_verified": True,
            "gateway_peak_connections": metrics["peak_connections"],
            "loopback_only": True, "http_sse_parity_verified": not self.fixture,
            "research_admitted": False, "orders_enabled": False,
        }


def run(work, *, fixture=False):
    with (
        GatewayWitness(fixture=fixture) as gateway,
        TapWitness(fixture=fixture, transport=gateway) as observer,
    ):
        try:
            root, pin, resources = capture(work, fixture=fixture, observer=observer)
        except TapRejected as exc:
            # Client failures hold fixed diagnostic codes or exception class
            # names, not market payloads, URLs or exception messages.
            with gateway.lock:
                failure = next((gateway.failure[p] for p in PRODUCTS
                                if p in gateway.failure), None)
            if failure:
                raise GatewayRejected("P0F3_GATEWAY_CLIENT:" + failure) from exc
            raise
        transport = gateway.finish()
        source = assess(root, pin, fixture=fixture, duration=15 if fixture else 180)
        match = compare(root, pin, source, observer.result, fixture=fixture)
    return {
        "source": source, "manifest_sha256": pin, "resources": resources,
        **match, "gateway": transport,
        "http_sse_parity_verified": transport["http_sse_parity_verified"],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--execute-public-180s", required=True, action="store_true")
    p.add_argument("--workdir", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    receipt = {
        "schema": "p0f3_http_sse_180s_v1", "source_sha": os.environ["GITHUB_SHA"],
        "run_id": int(os.environ["GITHUB_RUN_ID"]), "status": "FAIL",
        "synthetic": False, "http_sse_parity_verified": False,
        "actual_live_observer_parity_verified": False,
        "raw_archive_uploaded": False, "ephemeral_ci_storage": True,
        "research_admitted": False, "production_collector_promoted": False,
        "market_authentication_verified": False, "thirty_minute_approved": False,
        "five_hour_approved": False, "orders_enabled": False,
    }
    try:
        receipt.update(run(a.workdir))
        receipt["status"] = "PASS"
    except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
        receipt["failure"] = (
            str(exc) if isinstance(exc, GatewayRejected) else type(exc).__name__
        )
    a.output.write_text(json.dumps(receipt, sort_keys=True, allow_nan=False) + "\n")
    print("P0F3_" + receipt["status"], receipt.get("failure", ""), flush=True)
    return 0 if receipt["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
