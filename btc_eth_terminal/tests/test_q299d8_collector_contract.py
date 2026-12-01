"""D8 actual collector/observer and archive contract test, no external network."""
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path

from q292_resilient_gateway import ManagedSource, ResilientRoute
from q293_b4_diagnostics import manifest_receipt, observer_receipt
from q293_b5_resilience import both_ready, validate
from q293_dual_1800s import capture_path
from q293_epoch_audit import scan


class CollectorContract(unittest.TestCase):
    def test_dual_observer_actual_archive_and_shutdown(self):
        with tempfile.TemporaryDirectory(prefix="d8_") as directory:
            root = Path(directory)
            primary = ManagedSource("primary", root / "p", 30, True, max_restarts=0)
            secondary = ManagedSource("secondary", root / "s", 30, True, max_restarts=0)
            route = ResilientRoute(primary, secondary)
            deadline = time.monotonic() + 15
            try:
                while time.monotonic() < deadline:
                    body = route.read()
                    if both_ready(body):
                        validate(body, True)
                        break
                    time.sleep(.1)
                else:
                    self.fail("D8_DUAL_READY")
                end = time.monotonic() + 2
                while time.monotonic() < end:
                    body = route.read()
                    self.assertTrue(both_ready(body))
                    validate(body, True)
                    time.sleep(.1)
            finally:
                primary.close()
                secondary.close()
            for source in (primary, secondary):
                work = source.root / "attempt_01"
                archive = capture_path(work)
                self.assertIsNotNone(archive)
                raw = (archive / "manifest.json").read_bytes()
                manifest = json.loads(raw)
                self.assertEqual(manifest["producer_release"],
                                 "q299d8_synthetic_collector")
                self.assertTrue(manifest["finished"])
                self.assertFalse(manifest["ready_for_research"])
                self.assertEqual(manifest["faults"], [])
                result = scan(archive, hashlib.sha256(raw).hexdigest(), source.name)
                self.assertEqual(result["sealed_messages"], manifest["messages"])
                self.assertEqual(result["unsealed_entries_excluded"], 0)
                self.assertEqual(len(result["epochs"]), 1)
                self.assertTrue(
                    result["epochs"][0]["both_books_initialized_and_updated"])
                self.assertEqual(manifest_receipt(archive / "manifest.json")["status"],
                                 "MANIFEST_READ")
                receipt = observer_receipt(work / "observer_events.jsonl")
                self.assertEqual(receipt["status"], "VERIFIED")
