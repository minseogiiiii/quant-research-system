"""Real subprocess on offline synthetic source; no public socket in tests."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from p0f_public_180s import PreflightRejected, assess, capture, coverage


class PublicPreflightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root, cls.pin, cls.resources = capture(
            Path(folder.name).resolve() / "work", fixture=True
        )
        cls.path = cls.root / "manifest.json"
        cls.raw = cls.path.read_bytes()

    def tearDown(self):
        self.path.write_bytes(self.raw)

    def test_complete_fixture_has_independent_coverage(self):
        r = assess(self.root, self.pin, fixture=True, duration=15)
        self.assertTrue(r["single_connection_window_verified"])
        self.assertGreaterEqual(r["coverage"]["receiver_ready_span_ns"], 15 * 10**9)
        self.assertTrue(r["witness"]["three_replay_parity"])
        self.assertFalse(r["research_admitted"])
        self.assertFalse(r["actual_live_observer_parity_verified"])

    def test_fixture_cannot_qualify_as_public(self):
        with self.assertRaisesRegex(ValueError, "SOURCE_MODE"):
            assess(self.root, self.pin)

    def test_short_window_cannot_pass(self):
        m = json.loads(self.raw)
        with self.assertRaisesRegex(PreflightRejected, "RECEIVER_SPAN"):
            coverage(self.root, m, 180)

    def test_sigterm_not_duration_completion(self):
        m = json.loads(self.raw)
        m["finish_reason"] = "SIGTERM_QUARANTINE"
        raw = json.dumps(m).encode()
        self.path.write_bytes(raw)
        with self.assertRaisesRegex(PreflightRejected, "CLEAN_DIAGNOSTIC_WINDOW"):
            assess(self.root, hashlib.sha256(raw).hexdigest(), fixture=True,
                   duration=15)
