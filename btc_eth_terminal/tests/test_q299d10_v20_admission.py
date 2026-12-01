"""D10: real synthetic collector archives, unchanged independent validators."""
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path

from audit_soak import SoakAuditError, audit
from independent_soak_replay import replay
from q292_isolated_observer import ObserverProcess
from q292_resilient_gateway import ManagedSource, ResilientRoute
from q293_b5_resilience import both_ready
from q293_dual_1800s import capture_path
from q293_epoch_audit import scan


def until(route, predicate, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = route.read()
        if predicate(body):
            return body
        time.sleep(.08)
    raise AssertionError("D10_OBSERVER_DEADLINE")


def verify(archive, epochs):
    raw = (archive / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    primary = audit(archive)
    secondary = replay(archive)
    forensic = scan(archive, hashlib.sha256(raw).hexdigest(), "primary")
    assert manifest["adapter_variant"] == "D10_SYNTHETIC_EPOCH_WRITER"
    assert manifest["synthetic_fixture"] is True
    assert manifest["finished"] is True
    assert manifest["ready_for_research"] is False
    assert primary["status"] == "ARCHIVED_BUT_NOT_ADMITTED"
    assert primary["archived_source_consistency_passed"]
    assert not primary["eligible_for_point_in_time_feature_research"]
    assert primary["books_final"] == secondary["books_final"]
    assert primary["message_count"] == secondary["messages"]
    assert primary["message_count"] == forensic["sealed_messages"]
    assert primary["connection_count"] == secondary["connections"] == epochs
    assert forensic["unsealed_entries_excluded"] == 0
    assert not forensic["zero_gap_certified"]
    telemetry = manifest["resource_telemetry"]
    assert telemetry["disk_checks"] == manifest["messages"]
    assert telemetry["peak_rss_bytes"] > 0
    assert telemetry["min_available_disk_bytes"] > 0
    assert telemetry["total_write_latency_ns"] > 0
    assert 0 < telemetry["max_write_latency_ns"] <= telemetry["total_write_latency_ns"]
    assert telemetry["max_fsync_latency_ns"] > 0
    assert telemetry["archived_jsonl_bytes"] == sum(
        chunk["archived_line_bytes"] for chunk in manifest["chunks"])
    path = archive / "manifest.json"
    try:
        for key in ("archive_budget_bytes", "disk_checks", "archived_jsonl_bytes"):
            changed = json.loads(raw)
            changed["resource_telemetry"][key] = -1
            path.write_text(json.dumps(changed))
            with unittest.TestCase().assertRaises(SoakAuditError):
                audit(archive)
        changed = json.loads(raw)
        changed["ready_for_research"] = True
        path.write_text(json.dumps(changed))
        with unittest.TestCase().assertRaises(SoakAuditError):
            audit(archive)
    finally:
        path.write_bytes(raw)
    print("D10_ARCHIVE_VERIFIED", json.dumps({
        "epochs": epochs, "messages": manifest["messages"],
        "chunks": len(manifest["chunks"]), "books_final": primary["books_final"],
        "synthetic": True, "research_admission": False,
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
        "negative_controls": 4,
    }, sort_keys=True), flush=True)


class FullArchiveContract(unittest.TestCase):
    def exercise(self, inject):
        with tempfile.TemporaryDirectory(prefix="d10_") as directory:
            root = Path(directory)

            def factory(name, work, duration, synthetic):
                return ObserverProcess(name, work, duration, synthetic,
                                       fixture_fault="sequence" if inject else None)

            p = ManagedSource("primary", root / "p", 30, True, max_restarts=0)
            s = ManagedSource("secondary", root / "s", 30, True,
                              factory=factory, max_restarts=0)
            route = ResilientRoute(p, s)
            try:
                s.next_start = float("inf")
                until(route, lambda x: x["active_source"] == "primary")
                s.next_start = 0.0
                until(route, both_ready)
                if inject:
                    prior = s.admitted_session
                    (s.worker.work / "inject_fault").touch(mode=0o600)
                    until(route, lambda x: not both_ready(x))
                    until(route, both_ready)
                    self.assertNotEqual(prior, s.admitted_session)
                    self.assertEqual(s.attempts, 1)
                # Require ongoing L2 and heartbeat before sealing.
                end = time.monotonic() + 1
                while time.monotonic() < end:
                    self.assertTrue(both_ready(route.read()))
                    time.sleep(.08)
            finally:
                p.close()
                s.close()
            for source in (p, s):
                archive = capture_path(source.root / "attempt_01")
                self.assertIsNotNone(archive)
                verify(archive, 2 if inject and source is s else 1)

    def test_clean_synthetic(self):
        self.exercise(False)

    def test_sequence_gap_recovered_forensic_only(self):
        self.exercise(True)
