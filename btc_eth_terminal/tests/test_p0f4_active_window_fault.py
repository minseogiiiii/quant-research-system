"""Fault during an already streaming two-product window, never real market data."""

import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

from p0e4_quarantine_audit import verify as verify_quarantine
from p0f2_live_observer import TapRejected
from p0f4_failure_diagnostics import EntryFailure
from p0f4_offline_policy import PRODUCTS, PolicyRejected
from p0f4_process_guard import proc_session
from p0f4_segmented_fixture import SegmentedGateway, SegmentedTap
from p0f_public_180s import capture

REAL_POPEN = subprocess.Popen


class InjectingGateway(SegmentedGateway):
    def __init__(self, work, *, after_windows=0):
        super().__init__()
        self.work = work
        self.after_windows = after_windows
        self.pins = dict.fromkeys(PRODUCTS, 0)
        self.armed = False

    def get(self, opener, route, headers=None):
        code, data = super().get(opener, route, headers)
        parsed = urlsplit(route)
        if (
            parsed.path == "/api/v36/state"
            and code == 200
            and len(self.windows) == self.after_windows
        ):
            (product,) = parse_qs(parsed.query)["product"]
            with self.lock:
                self.pins[product] += 1
                # Allow each peer to complete its first exact HTTP/version pin.
                if not self.armed and min(self.pins.values()) >= 2:
                    self.active_peers_at_injection = self.server.metrics()[
                        "active_sse_connections"
                    ]
                    self.armed = True
                    (self.work / "inject_fault").touch()
        return code, data


class TrackedTap(SegmentedTap):
    def start(self, pid):
        self.pid = pid
        super().start(pid)


class ActiveWindowFaultTests(unittest.TestCase):
    def test_two_active_sse_peers_lose_source_and_all_handles_are_revoked(self):
        self.exercise("sequence", 0)

    def test_duplicate_in_seventh_window_does_not_promote_first_six(self):
        self.exercise("duplicate", 6)

    def test_repeated_open_in_seventh_window_revokes_without_resubscribing(self):
        self.exercise("open_twice_late", 6)

    def test_heartbeat_only_loss_revokes_both_active_books(self):
        self.exercise("heartbeat", 0)

    def assert_heartbeat_quarantine(self, work):
        (path,) = work.glob("soak_evidence/*/manifest.json")
        data = path.read_bytes()
        manifest = json.loads(data)
        self.assertEqual(manifest["finish_reason"], "P0F4_FIRST_SOURCE_FAULT")
        self.assertEqual(manifest["total_reconnects"], 0)
        self.assertFalse(manifest["ready_for_research"])
        self.assertFalse(manifest["orders_enabled"])
        (connection,) = manifest["connections"]
        self.assertEqual(connection["state"], "QUARANTINED")
        self.assertGreater(connection["heartbeat_count"], 0)
        (fault,) = manifest["faults"]
        self.assertEqual(fault["reason"], "HEARTBEAT_STALE_FORCE_CLOSE")
        witness = verify_quarantine(
            path.parent, hashlib.sha256(data).hexdigest(), fixture=True
        )
        self.assertTrue(witness["three_replay_parity"])
        self.assertEqual(witness["epochs"], 1)
        last_heartbeat_ns = None
        last_product_ns = {}
        for chunk in manifest["chunks"]:
            with (path.parent / chunk["file"]).open("rb") as rows:
                for row in rows:
                    env = json.loads(row)
                    wire = json.loads(env["raw_text"])
                    received = int(env["local_monotonic_ns"])
                    if wire["channel"] == "heartbeats":
                        last_heartbeat_ns = received
                    elif wire["channel"] == "l2_data":
                        for event in wire["events"]:
                            if event["type"] == "update":
                                last_product_ns[event["product_id"]] = received
        self.assertIsNotNone(last_heartbeat_ns)
        self.assertEqual(set(last_product_ns), set(PRODUCTS))
        # Both books must have continued for most of the real 4.5s heartbeat
        # timeout; a simultaneous total feed loss is not this fault.
        tail_ns = min(last_product_ns.values()) - last_heartbeat_ns
        self.assertGreaterEqual(tail_ns, 3_500_000_000)
        return {"heartbeat_fault": fault["reason"], "books_continued_ns": tail_ns}

    def exercise(self, fault, after_windows):
        def synthetic_popen(*args, **kwargs):
            env = kwargs["env"]
            if env["SOAK_TEST_FIXTURE"] != "1":
                raise AssertionError("FAULT_ONLY_IN_SYNTHETIC_FIXTURE")
            kwargs["env"] = env | {"Q292_SYNTHETIC_FAULT": fault}
            return REAL_POPEN(*args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve() / "work"
            with (
                InjectingGateway(work, after_windows=after_windows) as gateway,
                TrackedTap(transport=gateway) as tap,
                patch("p0f_public_180s.subprocess.Popen", synthetic_popen),
                patch("v36_live_gateway.LiveHandler.log_message"),
            ):
                with self.assertRaisesRegex(TapRejected, "P0F2_SOURCE_GAP") as failure:
                    capture(
                        work,
                        fixture=True,
                        observer=tap,
                        f4_fixture_guard=True,
                        f4_segmented_fixture=True,
                    )
                # Guard waits for the whole source session before returning.
                self.assertFalse(proc_session(tap.pid))
                self.assertIsNone(tap.result)
                self.assertTrue(gateway.armed)
                self.assertEqual(gateway.active_peers_at_injection, 2)
                self.assertFalse(gateway.complete.is_set())
                completed = len(gateway.windows)
                if fault == "heartbeat":
                    self.assertLess(completed, 7)
                else:
                    self.assertEqual(completed, after_windows)
                with self.assertRaises(PolicyRejected):
                    gateway.finish()
                opener = build_opener(ProxyHandler({}))
                session = gateway.schedule.session
                for product in PRODUCTS:
                    version = gateway.anchor[product]
                    param = urlencode({"product": product})
                    self.assertEqual(
                        gateway.get(opener, "/api/v36/snapshot?" + param)[0], 503
                    )
                    route = (
                        "/api/v36/state?"
                        + param
                        + f"&session={session}&version={version}"
                    )
                    self.assertEqual(gateway.get(opener, route)[0], 409)
                    headers = {"Last-Event-ID": f"v36:{session}:{product}:{version}"}
                    self.assertEqual(
                        gateway.get(opener, "/api/v36/stream?" + param, headers)[0], 409
                    )
                report = EntryFailure(
                    "receiver_monitor", failure.exception, work
                ).diagnostic
                self.assertIn("P0F2_SOURCE_GAP", report["codes"])
                heartbeat = (
                    self.assert_heartbeat_quarantine(work)
                    if fault == "heartbeat" else {}
                )
                if fault == "open_twice_late":
                    attempts = (work / "synthetic-send-attempts").read_text()
                    self.assertEqual(
                        attempts.splitlines(), ["level2", "market_trades", "heartbeats"]
                    )
                    self.assertEqual(
                        report["producer"]["producer_fault_codes"],
                        ["P0F4_OPEN_CALLBACK_REPEAT"],
                    )
                    self.assertNotIn("duplicate_snapshot", report["producer"])
                    (path,) = work.glob("soak_evidence/*/manifest.json")
                    manifest = json.loads(path.read_bytes())
                    self.assertEqual(manifest["total_reconnects"], 0)
                    self.assertFalse(manifest["ready_for_research"])
                    self.assertFalse(manifest["orders_enabled"])
                if fault == "duplicate":
                    self.assertEqual(report["producer"]["duplicate_snapshot"], {
                        "kind": "AFTER_COMMITTED_SNAPSHOT",
                        "product": "ETH-USD",
                        "network_root_cause_proven": False,
                    })
                    (manifest,) = work.glob("soak_evidence/*/manifest.json")
                    witness = verify_quarantine(
                        manifest.parent,
                        hashlib.sha256(manifest.read_bytes()).hexdigest(),
                        fixture=True,
                    )
                    self.assertTrue(witness["three_replay_parity"])
                    self.assertTrue(witness["permanent_ingress_denial"])
                    self.assertEqual(witness["epochs"], 1)
                    self.assertEqual(len(witness["rejected_raw_receipts"]), 1)
                    self.assertFalse(witness["research_admitted"])
                    self.assertFalse(witness["orders_enabled"])

            self.assertFalse(tap.thread.is_alive())
            self.assertFalse(gateway.runner.is_alive())
        print(
            "P0F4_ACTIVE_WINDOW_FAULT",
            json.dumps(
                {
                    "synthetic": True,
                    "source_gap": True,
                    "active_peers_at_injection": 2,
                    "completed_windows": completed,
                    **heartbeat,
                    "injected_fault": fault,
                    "both_state_and_cursor_revoked": True,
                    "child_reaped": True,
                    "run_qualified": False,
                    "live_retry_allowed": False,
                },
                sort_keys=True,
            ),
            flush=True,
        )
