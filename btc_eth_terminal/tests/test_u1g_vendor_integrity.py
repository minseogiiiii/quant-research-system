"""Regression tests for the separate exact-vendor integrity boundary."""

import shutil
import tempfile
import unittest
from pathlib import Path

from verify_fincept_vendor import ROOT, VENDOR, verify


class VendorIntegrityTests(unittest.TestCase):
    def test_exact_checkout(self):
        self.assertEqual(len(verify(ROOT)), 7)

    def test_mutations_fail_closed(self):
        for mode in ("payload", "manifest", "extra", "symlink"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                vendor = root / VENDOR
                shutil.copytree(
                    ROOT / VENDOR,
                    vendor,
                    ignore=shutil.ignore_patterns("__pycache__"),
                )
                if mode == "payload":
                    (vendor / "base/metrics.py").write_bytes(b"corrupt")
                elif mode == "manifest":
                    (vendor / "UPSTREAM.json").write_bytes(b"{}")
                elif mode == "extra":
                    (vendor / "unregistered.py").write_text("pass\n")
                else:
                    (vendor / "alias.py").symlink_to(vendor / "base/metrics.py")
                with self.assertRaises(ValueError):
                    verify(root)


if __name__ == "__main__":
    unittest.main()
