"""P0-F2: PID-bound diagnostic TAP, full stream parity with sealed archive.

No public server, orders, source admission or long-duration authorization.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import struct
import threading
import time
from pathlib import Path

from independent_soak_replay import strict_json
from p0f_public_180s import COLLECTOR, assess, capture
from q292_dual_gateway import CheckedEngine
from q293_epoch_audit import digest_book

PRODUCTS = ("BTC-USD", "ETH-USD")
MAX_LINE = 9_000_000
MAX_BYTES = 500_000_000
MAX_MESSAGES = 200_000


class TapRejected(ValueError):
    pass


def need(ok, reason):
    if not ok:
        raise TapRejected("P0F2_" + reason)


class TapWitness:
    def __init__(self, *, fixture, transport=None):
        self.fixture = fixture
        self.transport = transport
        self.listener = self.client = self.thread = None
        self.stop = threading.Event()
        self.failure = None
        self.result = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stop.set()
        for sock in (self.client, self.listener):
            if sock is not None:
                sock.close()
        if self.thread is not None:
            self.thread.join(timeout=5)
            need(not self.thread.is_alive(), "READER_CLEANUP")

    def prepare(self, work):
        path = work / "tap.sock"
        need(len(os.fsencode(path)) <= 100, "IPC_PATH")
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(str(path))
        os.chmod(path, 0o600)
        self.listener.listen(1)
        self.listener.settimeout(.25)
        return path

    def start(self, pid):
        self.thread = threading.Thread(target=self.receive, args=(pid,), daemon=True)
        self.thread.start()

    def finish(self):
        self.thread.join(timeout=10)
        need(not self.thread.is_alive(), "EOF_TIMEOUT")
        need(self.failure is None and self.result is not None,
             self.failure or "MISSING_TAP_RESULT")

    def on_eof(self, count, total):
        """Optional completion witness for bounded composed captures."""

    def receive(self, pid):
        engine = None
        try:
            until = time.monotonic() + 10
            while not self.stop.is_set() and time.monotonic() < until:
                try:
                    self.client, _ = self.listener.accept()
                    break
                except TimeoutError:
                    continue
            need(self.client is not None, "IPC_ACCEPT")
            peer = self.client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            actual_pid, uid, _ = struct.unpack("3i", peer)
            need((actual_pid, uid) == (pid, os.getuid()), "IPC_PEER")
            # LIVE_SOURCE is local runtime provenance only. No venue attestation.
            # This engine never serves public state in this diagnostic.
            engine = CheckedEngine(
                mode="ARCHIVE_SIMULATION" if self.fixture else "LIVE_SOURCE",
                collector_runtime_verified=not self.fixture,
                collector_script_sha256=hashlib.sha256(
                    COLLECTOR.read_bytes()
                ).hexdigest(),
            )
            if self.transport is not None:
                self.transport.start(engine)
            h = hashlib.sha256()
            buffer = bytearray()
            count = total = checks = max_age = 0
            last_check = 0
            first_ready = last_ready = None
            self.client.settimeout(.25)
            while not self.stop.is_set():
                try:
                    data = self.client.recv(65536)
                except TimeoutError:
                    continue
                if not data:
                    break
                buffer.extend(data)
                need(len(buffer) <= MAX_LINE + 65536, "BUFFER_BOUND")
                while (idx := buffer.find(b"\n")) >= 0:
                    line = bytes(buffer[:idx + 1])
                    del buffer[:idx + 1]
                    need(0 < len(line) <= MAX_LINE, "FRAME_BOUND")
                    need(not line.startswith(b"V36_TAP_CONTROL "), "SOURCE_GAP")
                    count += 1
                    total += len(line)
                    need(count <= MAX_MESSAGES and total <= MAX_BYTES, "STREAM_BOUND")
                    h.update(line)
                    engine.consume(line)
                    if self.transport is not None:
                        self.transport.observe(engine)
                    need(not engine.witness_failure and engine.connection_id == 0
                         and engine.seq == count - 1, "OBSERVER_SEQUENCE")
                    now = time.monotonic_ns()
                    if now - last_check >= 500_000_000:
                        last_check = now
                        pair = engine.checked_pair()
                        if pair is not None:
                            health, rows = pair
                            need(
                                health["status"] == "HEALTHY"
                                and health["execution_authorized"] is False
                                and health["trading_enabled"] is False
                                and set(rows) == set(PRODUCTS),
                                "OBSERVER_AUTHORITY",
                            )
                            wall = time.time_ns() // 1_000_000
                            ages = [wall - r["source_last_l2_receiver_ms"]
                                    for r in rows.values()]
                            need(all(0 <= age <= 3500 for age in ages), "STATE_AGE")
                            max_age = max(max_age, *ages)
                            checks += 1
                            if first_ready is None:
                                first_ready = now
                            last_ready = now
                        elif first_ready is not None:
                            need(engine.status == "HEALTHY", "OBSERVER_DEGRADED")
            need(not self.stop.is_set(), "TRUNCATED_TAP")
            self.on_eof(count, total)
            need(not buffer, "TRUNCATED_TAP")
            need(
                engine.status == "HEALTHY" and not engine.witness_failure
                and engine.messages == count and engine.seq == count - 1
                and engine.shadow_seq == count - 1 and engine.gaps == 0
                and engine.failures == 0 and first_ready is not None,
                "FINAL_OBSERVER",
            )
            books = {}
            for p in PRODUCTS:
                need(engine.books[p].level == engine.shadow[p], "FINAL_BOOK")
                books[p] = digest_book(engine.shadow[p])
            self.result = {
                "messages": count, "bytes": total, "stream_sha256": h.hexdigest(),
                "book_sha256": books, "pid_uid_bound": True,
                "checked_state_samples": checks, "max_sampled_state_age_ms": max_age,
                "checked_state_span_ns": last_ready - first_ready,
                "last_sequence": engine.seq, "source_gaps": engine.gaps,
            }
            if self.transport is not None:
                self.transport.drain(engine)
        except Exception as exc:
            self.failure = (
                str(exc).removeprefix("P0F2_") if isinstance(exc, TapRejected)
                else type(exc).__name__
            )
        finally:
            if engine is not None:
                engine.stopped()
            if self.client is not None:
                self.client.close()


def compare(root, pin, source, observed, *, fixture):
    raw = (root / "manifest.json").read_bytes()
    need(hashlib.sha256(raw).hexdigest() == pin, "MANIFEST_PIN")
    m = strict_json(raw)
    h = hashlib.sha256()
    size = 0
    for ch in m["chunks"]:
        with (root / ch["file"]).open("rb") as stream:
            local = hashlib.sha256()
            while block := stream.read(1024 * 1024):
                size += len(block)
                need(size <= MAX_BYTES, "ARCHIVE_BOUND")
                h.update(block)
                local.update(block)
            need(local.hexdigest() == ch["archive_sha256"], "CHUNK_PIN")
    need(
        observed["messages"] == source["witness"]["messages"] == m["messages"]
        and observed["last_sequence"] == m["messages"] - 1
        and observed["bytes"] == size
        and observed["stream_sha256"] == h.hexdigest(),
        "TAP_ARCHIVE_MISMATCH",
    )
    need(observed["book_sha256"] == source["witness"]["book_sha256"],
         "TAP_BOOK_MISMATCH")
    need(
        observed["pid_uid_bound"] is True and observed["source_gaps"] == 0
        and observed["checked_state_samples"] >= (10 if fixture else 120)
        and observed["checked_state_span_ns"] >= (10 if fixture else 170) * 10**9
        and observed["max_sampled_state_age_ms"] <= 3500,
        "LIVE_SAMPLE_COVERAGE",
    )
    need(hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest() == pin,
         "MANIFEST_CHANGED")
    return {
        "tap": observed, "sealed_stream_sha256": h.hexdigest(),
        "tap_archive_byte_parity": True, "tap_book_parity": True,
        "actual_live_observer_parity_verified": not fixture,
        "http_sse_parity_verified": False,
        "research_admitted": False, "orders_enabled": False,
    }


def run(work, *, fixture=False):
    with TapWitness(fixture=fixture) as observer:
        root, pin, resources = capture(work, fixture=fixture, observer=observer)
        source = assess(root, pin, fixture=fixture, duration=15 if fixture else 180)
        match = compare(root, pin, source, observer.result, fixture=fixture)
    return {"source": source, "manifest_sha256": pin, "resources": resources, **match}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--execute-public-180s", required=True, action="store_true")
    p.add_argument("--workdir", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    receipt = {
        "schema": "p0f2_live_observer_180s_v1",
        "source_sha": os.environ["GITHUB_SHA"],
        "run_id": int(os.environ["GITHUB_RUN_ID"]),
        "status": "FAIL", "synthetic": False,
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
            str(exc) if isinstance(exc, TapRejected) else type(exc).__name__
        )
    a.output.write_text(json.dumps(receipt, sort_keys=True, allow_nan=False) + "\n")
    print("P0F2_" + receipt["status"], receipt.get("failure", ""), flush=True)
    return 0 if receipt["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
