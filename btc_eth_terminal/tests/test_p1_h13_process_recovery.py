"""Actual subprocess termination around H13 publication; synthetic local disk only."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from h2_native_benchmark import generate
from h13_native_store import import_archive, inventory

CHILD = """
import os
import sys
from pathlib import Path
from h13_native_store import import_archive

store, raw, pin, when = sys.argv[1:]
target = Path(store) / "sessions" / pin
original = os.rename

def injected(src, dst, *args, **kwargs):
    if Path(dst) == target:
        if when == "before":
            os._exit(77)
        original(src, dst, *args, **kwargs)
        os._exit(78)
    return original(src, dst, *args, **kwargs)

os.rename = injected
import_archive(Path(store), Path(raw), pin, fixture=True)
raise AssertionError("publication injection not reached")
"""


class ProcessRecoveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store = self.root / "store"
        self.raw = self.root / "raw"
        self.pin, *_ = generate(self.raw, 150000, levels=8)

    def crash(self, when, code):
        result = subprocess.run(
            [
                sys.executable, "-c", CHILD, str(self.store),
                str(self.raw), self.pin, when,
            ],
            env=dict(os.environ),
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_crash_before_rename_quarantines_and_allows_retry(self):
        self.crash("before", 77)
        first = inventory(self.store, fixture=True, reaudit=True)
        self.assertIsNone(first["catalog"])
        self.assertEqual(first["unpublished_attempts"], 1)
        self.assertFalse((self.store / "sessions" / self.pin).exists())
        receipt = import_archive(self.store, self.raw, self.pin, fixture=True)
        second = inventory(self.store, fixture=True, reaudit=True)
        self.assertEqual(second["catalog"]["session_count"], 1)
        self.assertEqual(second["unpublished_attempts"], 1)
        self.assertTrue(second["raw_chunks_reaudited"])
        self.assertEqual(
            second["catalog"]["sessions"][0]["dataset_receipt_sha256"],
            receipt["dataset_receipt_sha256"],
        )

    def test_crash_after_rename_reaudits_and_rejects_duplicate(self):
        self.crash("after", 78)
        first = inventory(self.store, fixture=True, reaudit=True)
        self.assertEqual(first["catalog"]["session_count"], 1)
        self.assertEqual(first["unpublished_attempts"], 0)
        self.assertTrue(first["raw_chunks_reaudited"])
        self.assertEqual(first["raw_audits"][0]["source_manifest_sha256"], self.pin)
        with self.assertRaisesRegex(ValueError, "DUPLICATE_OR_PIN"):
            import_archive(self.store, self.raw, self.pin, fixture=True)
        second = inventory(self.store, fixture=True, reaudit=True)
        self.assertEqual(first, second)
        self.assertFalse(second["execution_authorized"])
