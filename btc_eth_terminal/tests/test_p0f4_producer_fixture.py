"""Exercise strict producer first-gap shutdown without external market access."""

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from p0f4_failure_diagnostics import producer_summary
from p0f_public_180s import COLLECTOR, MOCK


def run_producer(work, *, preload=True, **overrides):
    env = {
        "PATH": os.environ["PATH"],
        "P0E_QUARANTINE_CANDIDATE": "1",
        "P0F4_QUALIFICATION_MODE": "fixture-v1",
        "SOAK_TEST_FIXTURE": "1",
        "V36_TAP_FIXTURE_MODE": "1",
        "SOAK_DURATION_SECONDS": "15",
        "SOAK_RAW_BUDGET_BYTES": "10500000",
        "SOAK_ARCHIVE_BUDGET_BYTES": "13500000",
    } | overrides
    if env["P0F4_QUALIFICATION_MODE"] is None:
        del env["P0F4_QUALIFICATION_MODE"]
    return subprocess.run(
        ["node", *(["--import", str(MOCK)] if preload else []), str(COLLECTOR)],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        timeout=12,
        check=False,
    )


class ProducerFixtureTests(unittest.TestCase):
    def test_first_sequence_gap_seals_quarantine_without_new_epoch(self):
        with tempfile.TemporaryDirectory() as work:
            (Path(work) / "inject_fault").touch()
            run = run_producer(work, Q292_SYNTHETIC_FAULT="sequence")
            self.assertEqual(run.returncode, 2, run.stderr)
            (path,) = Path(work).glob("soak_evidence/*/manifest.json")
            manifest = json.loads(path.read_bytes())
            self.assertTrue(manifest["finished"])
            self.assertTrue(manifest["synthetic_fixture"])
            self.assertFalse(manifest["ready_for_research"])
            self.assertFalse(manifest["orders_enabled"])
            self.assertEqual(manifest["finish_reason"], "P0F4_FIRST_SOURCE_FAULT")
            self.assertEqual(manifest["total_reconnects"], 0)
            (conn,) = manifest["connections"]
            self.assertTrue(conn["integrity_fault"])
            self.assertEqual(conn["state"], "QUARANTINED")
            self.assertGreaterEqual(conn["messages"], 1)
            (fault,) = manifest["faults"]
            self.assertIn("SEQUENCE_GAP", fault["reason"])

    def test_duplicate_snapshot_producer_quarantines_and_exports_only_subtype(self):
        cases = (
            ("duplicate", "AFTER_COMMITTED_SNAPSHOT", 2),
            ("within_envelope", "WITHIN_ONE_ENVELOPE", 0),
        )
        for fault, kind, committed_messages in cases:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp).resolve()
                (work / "inject_fault").touch()
                run = run_producer(work, Q292_SYNTHETIC_FAULT=fault)
                self.assertEqual(run.returncode, 2, run.stderr)
                (path,) = work.glob("soak_evidence/*/manifest.json")
                m = json.loads(path.read_bytes())
                self.assertEqual(m["messages"], committed_messages)
                self.assertEqual(m["total_reconnects"], 0)
                self.assertFalse(m["orders_enabled"])
                self.assertFalse(m["ready_for_research"])
                result = producer_summary(work)
                self.assertEqual(result["producer_fault_codes"], ["DUP_SNAPSHOT"])
                self.assertEqual(result["duplicate_snapshot"], {
                    "product": "ETH-USD",
                    "kind": kind,
                    "network_root_cause_proven": False,
                })
                self.assertNotIn("raw_sha256", json.dumps(result))
                conn = m["connections"][0]
                conn["duplicate_snapshot_receipt"]["prior_updates"] += 1
                path.write_text(json.dumps(m))
                result = producer_summary(work)
                self.assertEqual(result["producer_fault_codes"], ["DUP_SNAPSHOT"])
                self.assertNotIn("duplicate_snapshot", result)

    def test_duplicate_subtype_requires_the_retained_bytes_not_just_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            (work / "inject_fault").touch()
            self.assertEqual(run_producer(
                work, Q292_SYNTHETIC_FAULT="within_envelope"
            ).returncode, 2)
            (path,) = work.glob("soak_evidence/*/manifest.json")
            manifest = json.loads(path.read_bytes())
            conn = manifest["connections"][0]
            retained = conn["rejected_raw_receipt"]
            raw_path = path.parent / retained["file"]
            original = raw_path.read_bytes()
            self.assertEqual(
                producer_summary(work)["duplicate_snapshot"]["kind"],
                "WITHIN_ONE_ENVELOPE",
            )
            raw_path.write_bytes(original + b" ")
            self.assertNotIn("duplicate_snapshot", producer_summary(work))
            raw_path.unlink()
            target = work / "outside-proof"
            target.write_bytes(original)
            raw_path.symlink_to(target)
            self.assertNotIn("duplicate_snapshot", producer_summary(work))
            raw_path.unlink()
            os.link(target, raw_path)
            self.assertNotIn("duplicate_snapshot", producer_summary(work))
            raw_path.unlink()
            self.assertNotIn("duplicate_snapshot", producer_summary(work))
            # Repin equal receipt hashes but remove the earlier ETH snapshot.
            # Hash equality and the claimed event index alone are not evidence.
            wire = json.loads(original)
            wire["events"][1]["product_id"] = "BTC-USD"
            spoof = json.dumps(wire).encode()
            digest = hashlib.sha256(spoof).hexdigest()
            retained.update(raw_bytes=len(spoof), retained_bytes=len(spoof),
                            raw_sha256=digest)
            conn["duplicate_snapshot_receipt"]["raw_sha256"] = digest
            raw_path.write_bytes(spoof)
            path.write_text(json.dumps(manifest))
            result = producer_summary(work)
            self.assertEqual(result["producer_fault_codes"], ["DUP_SNAPSHOT"])
            self.assertNotIn("duplicate_snapshot", result)

    def test_after_committed_snapshot_requires_earlier_archived_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            (work / "inject_fault").touch()
            self.assertEqual(run_producer(
                work, Q292_SYNTHETIC_FAULT="duplicate"
            ).returncode, 2)
            (path,) = work.glob("soak_evidence/*/manifest.json")
            manifest = json.loads(path.read_bytes())
            self.assertEqual(
                producer_summary(work)["duplicate_snapshot"]["kind"],
                "AFTER_COMMITTED_SNAPSHOT",
            )
            chunk = manifest["chunks"][0]
            archive = path.parent / chunk["file"]
            original = archive.read_bytes()
            archive.unlink()
            result = producer_summary(work)
            self.assertEqual(result["producer_fault_codes"], ["DUP_SNAPSHOT"])
            self.assertNotIn("duplicate_snapshot", result)
            # Even internally consistent replacement hashes cannot establish an
            # earlier ETH snapshot if the archived events contain none.
            envelopes = [json.loads(line) for line in original.splitlines()]
            for envelope in envelopes:
                wire = json.loads(envelope["raw_text"])
                for event in wire["events"]:
                    if (
                        event.get("type") == "snapshot"
                        and event.get("product_id") == "ETH-USD"
                    ):
                        event["product_id"] = "BTC-USD"
                raw = json.dumps(wire)
                envelope.update(
                    raw_text=raw, sha256=hashlib.sha256(raw.encode()).hexdigest()
                )
            spoof = "".join(json.dumps(e) + "\n" for e in envelopes).encode()
            archive.write_bytes(spoof)
            chunk.update(archived_line_bytes=len(spoof),
                         archive_sha256=hashlib.sha256(spoof).hexdigest())
            path.write_text(json.dumps(manifest))
            result = producer_summary(work)
            self.assertEqual(result["producer_fault_codes"], ["DUP_SNAPSHOT"])
            self.assertNotIn("duplicate_snapshot", result)

    def test_transport_callback_faults_stop_without_resending(self):
        cases = (
            ("open_twice", "P0F4_OPEN_CALLBACK_REPEAT", 3),
            ("send_throws", "P0F4_SUBSCRIBE_SEND_FAILED", 2),
        )
        for fault, code, sends in cases:
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp).resolve()
                run = run_producer(work, Q292_SYNTHETIC_FAULT=fault)
                self.assertEqual(run.returncode, 2, run.stderr)
                (path,) = work.glob("soak_evidence/*/manifest.json")
                manifest = json.loads(path.read_bytes())
                self.assertEqual(manifest["total_reconnects"], 0)
                self.assertFalse(manifest["ready_for_research"])
                self.assertEqual(manifest["messages"], int(fault == "open_twice"))
                attempts = (work / "synthetic-send-attempts").read_text().splitlines()
                self.assertEqual(
                    attempts, ["level2", "market_trades", "heartbeats"][:sends]
                )
                self.assertEqual(producer_summary(work), {
                    "manifest_present": True,
                    "finished": True,
                    "finish_codes": ["P0F4_FIRST_SOURCE_FAULT"],
                    "producer_fault_codes": [code],
                })

    def test_open_reentered_during_send_stops_before_next_subscription(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            run = run_producer(work, Q292_SYNTHETIC_FAULT="open_during_send")
            self.assertEqual(run.returncode, 2, run.stderr)
            (path,) = work.glob("soak_evidence/*/manifest.json")
            manifest = json.loads(path.read_bytes())
            (conn,) = manifest["connections"]
            self.assertEqual(conn["state"], "QUARANTINED")
            self.assertEqual(manifest["messages"], 0)
            self.assertEqual(manifest["total_reconnects"], 0)
            self.assertEqual(manifest["chunks"], [])
            self.assertFalse(manifest["ready_for_research"])
            self.assertEqual(
                (work / "synthetic-send-attempts").read_text().splitlines(), ["level2"]
            )
            self.assertEqual(
                (work / "synthetic-close-attempts").read_text().splitlines(), ["close"]
            )
            self.assertEqual(producer_summary(work), {
                "manifest_present": True,
                "finished": True,
                "finish_codes": ["P0F4_FIRST_SOURCE_FAULT"],
                "producer_fault_codes": ["P0F4_OPEN_CALLBACK_REPEAT"],
            })

    def test_oversized_first_snapshot_never_commits(self):
        with tempfile.TemporaryDirectory() as work:
            run = run_producer(work, SOAK_RAW_BUDGET_BYTES="1024")
            self.assertEqual(run.returncode, 2, run.stderr)
            (path,) = Path(work).glob("soak_evidence/*/manifest.json")
            manifest = json.loads(path.read_bytes())
            self.assertTrue(manifest["finished"])
            self.assertEqual(manifest["finish_reason"], "NONRECOVERABLE_STORAGE_LIMIT")
            self.assertEqual(manifest["total_reconnects"], 0)
            self.assertEqual(manifest["messages"], 0)
            self.assertEqual(manifest["chunks"], [])
            (fault,) = manifest["faults"]
            self.assertIn("SIZE_CAP", fault["reason"])

    def test_strict_profile_rejects_scope_drift_before_creating_archive(self):
        changes = (
            {
                "SOAK_TEST_FIXTURE": "0",
                "V36_TAP_FIXTURE_MODE": "",
                "P0E_REAL_PREFLIGHT": "1",
            },
            {"SOAK_DURATION_SECONDS": "1800"},
            {"SOAK_ARCHIVE_BUDGET_BYTES": "500000001"},
            {"SOAK_RAW_BUDGET_BYTES": "500000001"},
            {"P0F4_QUALIFICATION_MODE": "unknown"},
        )
        for patch in changes:
            with self.subTest(patch=patch), tempfile.TemporaryDirectory() as work:
                run = run_producer(
                    work, preload=patch.get("SOAK_TEST_FIXTURE") != "0", **patch
                )
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("P0F4_QUALIFICATION_FIXTURE_ONLY", run.stderr)
                self.assertFalse((Path(work) / "soak_evidence").exists())

    def test_original_uninstrumented_public_duration_gate_remains_180_seconds(self):
        with tempfile.TemporaryDirectory() as work:
            run = run_producer(
                work,
                preload=False,
                P0F4_QUALIFICATION_MODE=None,
                SOAK_TEST_FIXTURE="0",
                V36_TAP_FIXTURE_MODE="",
                SOAK_DURATION_SECONDS="181",
                P0E_REAL_PREFLIGHT="1",
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("P0E_REAL_PREFLIGHT_GATED", run.stderr)
            self.assertFalse((Path(work) / "soak_evidence").exists())
