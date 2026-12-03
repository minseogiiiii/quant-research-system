"""Test exact extraction and H13 publication, never substitute fixture for Q7."""
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from h2_native_benchmark import generate
from h13_native_store import import_archive, inventory
from p1b_frozen_q7_import import extract_source, run


class FrozenImportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.raw = self.root / "original"
        self.pin, *_ = generate(self.raw, 150000, levels=8)
        self.manifest = json.loads((self.raw / "manifest.json").read_bytes())
        self.prefix = "fixture/archive/"
        self.package = self.root / "fixture.zip"

    def pack(self, *, manifest=None, corrupt=False):
        with zipfile.ZipFile(self.package, "w") as z:
            raw = (
                (self.raw / "manifest.json").read_bytes() if manifest is None
                else json.dumps(manifest).encode()
            )
            z.writestr(self.prefix + "manifest.json", raw)
            for ch in self.manifest["chunks"]:
                name = ch["file"]
                body = (self.raw / name).read_bytes()
                if corrupt:
                    body = body[:-1] + b"x"
                z.writestr(self.prefix + name, body)
            z.writestr("fixture/ignored.py", "raise RuntimeError('never execute')")
        return hashlib.sha256(raw).hexdigest()

    def extract(self, pin, *, fixture=True):
        with zipfile.ZipFile(self.package) as z:
            extract_source(z, self.root / "extracted", self.prefix, pin,
                           fixture=fixture)

    def test_actual_data_only_extraction_and_h13_import(self):
        self.assertEqual(self.pack(), self.pin)
        before = self.package.read_bytes()
        self.extract(self.pin)
        receipt = import_archive(
            self.root / "store", self.root / "extracted", self.pin, fixture=True
        )
        result = inventory(self.root / "store", fixture=True, reaudit=True)
        self.assertEqual(result["catalog"]["session_count"], 1)
        self.assertTrue(result["raw_chunks_reaudited"])
        self.assertEqual(receipt["source_kind"], "SYNTHETIC_TEST_ONLY")
        self.assertEqual(before, self.package.read_bytes())
        self.assertEqual(
            {p.name for p in (self.root / "extracted").iterdir()},
            {"manifest.json", "chunks"},
        )

    def test_fixture_cannot_enter_real_source_branch(self):
        self.pack()
        with self.assertRaisesRegex(ValueError, "SOURCE_KIND"):
            self.extract(self.pin, fixture=False)

    def test_frozen_public_entry_rejects_unrelated_zip(self):
        self.pack()
        with self.assertRaisesRegex(ValueError, "Q13_RELEASE_MISSING_OR_SIZE"):
            run(self.package, self.root / "store")
        self.assertFalse((self.root / "store").exists())

    def test_bad_manifest_pin(self):
        self.pack()
        with self.assertRaisesRegex(ValueError, "MANIFEST_PIN"):
            self.extract("0" * 64)

    def test_corrupted_chunk_rejected(self):
        self.pack(corrupt=True)
        with self.assertRaisesRegex(ValueError, "CHUNK_HASH"):
            self.extract(self.pin)

    def test_traversal_rejected_even_after_repin(self):
        self.manifest["chunks"][0]["file"] = "../escape"
        # Build a manifest-only zip to exercise the path contract.
        raw = json.dumps(self.manifest).encode()
        with zipfile.ZipFile(self.package, "w") as z:
            z.writestr(self.prefix + "manifest.json", raw)
        with self.assertRaisesRegex(ValueError, "CHUNK_CONTRACT"):
            self.extract(hashlib.sha256(raw).hexdigest())
        self.assertFalse((self.root / "extracted").exists())
