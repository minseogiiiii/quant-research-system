"""Real parent clock, loopback and worker under strictly synthetic traffic."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from p0d32_fixture_controller import FixtureController
from p0d32_offline_policy import NS, RESERVE, RSS
from p0f4_process_guard import proc_session

CHILD = Path(__file__).resolve().with_name("p0d32_loopback_child.fixture.mjs")
UTC = "2026-01-01T00:00:00.000Z"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class RealClockLoopbackTests(unittest.TestCase):
    def test_timed_source_then_disk_fault_fences_and_seals_exact_accepted_prefix(self):
        with (
            tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP")) as td,
            socket.socket() as server,
        ):
            work = Path(td).resolve()
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            server.settimeout(5)
            ctl = FixtureController(
                work / "archive", start_ns=time.monotonic_ns(),
                free_bytes=shutil.disk_usage(work).free,
            )
            self.assertIsNone(ctl.reason)
            child = subprocess.Popen(
                ["node", str(CHILD), str(work), str(server.getsockname()[1])],
                env={"PATH": os.environ["PATH"], "P0D32_SYNTHETIC_ONLY": "1"},
                start_new_session=True,
                stdin=subprocess.DEVNULL,
            )
            try:
                sock, peer = server.accept()
                self.assertEqual(peer[0], "127.0.0.1")
                rss = 1
                wire_lines, ack_hashes = [], []
                archive_bytes = wire_bytes = queue_peak = 0
                min_free = shutil.disk_usage(work).free
                with sock, sock.makefile("rb") as incoming:
                    sock.settimeout(5)
                    for seq in range(26):
                        product = ("BTC-USD", "ETH-USD")[seq % 2]
                        payload = json.dumps({
                            "channel": "l2_data", "sequence_num": seq, "timestamp": UTC,
                            "events": [{
                                "product_id": product,
                                "type": "snapshot" if seq < 2 else "update",
                                "updates": [{"side": "bid", "price_level": "100",
                                             "new_quantity": "1"}],
                            }],
                        }, separators=(",", ":")).encode()
                        available = shutil.disk_usage(work).free
                        min_free = min(min_free, available)
                        ceiling = len(payload) + 512
                        self.assertTrue(ctl.admit_fixture_record(
                            raw=wire_bytes, archived=archive_bytes, messages=seq,
                            rss=rss, free_bytes=available,
                            next_raw=len(payload), next_line=ceiling,
                        ))
                        sock.sendall(payload + b"\n")
                        line = incoming.readline(1024)
                        self.assertTrue(line.endswith(b"\n") and len(line) < 1024)
                        ack = json.loads(line)
                        self.assertEqual(ack["seq"], seq)
                        self.assertLessEqual(ack["encoded"], ceiling)
                        self.assertEqual(ack["peak_queue"], 1)
                        queue_peak = max(queue_peak, ack["peak_queue"])
                        wire_bytes += len(payload)
                        archive_bytes += ack["encoded"]
                        rss = max(rss, ack["rss"])
                        wire_lines.append(payload)
                        ack_hashes.append(ack["ack_sha"])
                        if seq == 1:
                            self.assertTrue(ctl.accept_fixture_ready(ack["pin"], 1))
                        else:
                            self.assertIsNone(ack["pin"])
                        if seq >= 2:
                            time.sleep(.09)
                    elapsed = time.monotonic_ns() - ctl.ready_ns
                    self.assertGreaterEqual(elapsed, 2 * NS)
                    self.assertLess(elapsed, 10 * NS)
                    self.assertFalse(ctl.admit_fixture_record(
                        raw=wire_bytes, archived=archive_bytes,
                        messages=len(wire_lines),
                        rss=rss, free_bytes=RESERVE, next_raw=1, next_line=2,
                    ))
                    now = time.monotonic_ns()
                    final = ctl.close_fixture(
                        child, escalate_ns=now + NS, hard_ns=now + 3 * NS
                    )
                    self.assertEqual(child.returncode, 0)
                    self.assertEqual(proc_session(child.pid), {})
                    self.assertEqual(sock.recv(1), b"")
                self.assertEqual(final["fence_reason"], "D32_DISK_FENCE")
                self.assertFalse(final["qualification_verified"])
                self.assertLess(rss, RSS)
                root = work / "archive"
                manifest = json.loads((root / "manifest.json").read_bytes())
                self.assertFalse(manifest["ready_for_research"])
                self.assertEqual(manifest["total_reconnects"], 0)
                self.assertEqual(manifest["messages"], len(wire_lines))
                committed, records, read_bytes = [], [], 0
                for chunk in manifest["chunks"]:
                    data = (root / chunk["file"]).read_bytes()
                    self.assertEqual(sha(data), chunk["archive_sha256"])
                    read_bytes += len(data)
                    for row in data.splitlines(keepends=True):
                        records.append(sha(row))
                        committed.append(json.loads(row)["raw_text"].encode())
                self.assertEqual(records, ack_hashes)
                self.assertEqual(committed, wire_lines)
                self.assertEqual(read_bytes, archive_bytes)
                print("D32_REAL_CLOCK_LOOPBACK", json.dumps({
                    "synthetic": True, "ready_span_ns": elapsed,
                    "accepted_messages": len(wire_lines),
                    "archive_line_bytes": archive_bytes, "peak_rss_bytes": rss,
                    "min_free_bytes": min_free, "queue_peak_records": queue_peak,
                    "first_fault": final["fence_reason"], "child_reaped": True,
                    "market_observation_verified": False,
                }, sort_keys=True), flush=True)
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=2)

    def test_peer_eof_without_explicit_fence_cannot_seal_success(self):
        with tempfile.TemporaryDirectory() as td, socket.socket() as server:
            work = Path(td).resolve()
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            server.settimeout(5)
            child = subprocess.Popen(
                ["node", str(CHILD), str(work), str(server.getsockname()[1])],
                env={"PATH": os.environ["PATH"], "P0D32_SYNTHETIC_ONLY": "1"},
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                sock, peer = server.accept()
                self.assertEqual(peer[0], "127.0.0.1")
                sock.close()
                self.assertNotEqual(child.wait(timeout=3), 0)
                self.assertEqual(proc_session(child.pid), {})
                m = json.loads((work / "archive" / "manifest.json").read_bytes())
                self.assertFalse(m["finished"])
                self.assertFalse(m["ready_for_research"])
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=2)
