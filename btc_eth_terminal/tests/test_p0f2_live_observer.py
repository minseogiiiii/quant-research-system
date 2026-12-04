"""Actual child process and Unix tap, offline fixture only."""
import copy
import tempfile
import unittest
from pathlib import Path

from p0f_public_180s import assess, capture
from p0f2_live_observer import TapRejected, TapWitness, compare


class ObserverParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        with TapWitness(fixture=True) as tap:
            cls.root, cls.pin, _ = capture(
                Path(folder.name).resolve() / "work", fixture=True, observer=tap
            )
            cls.observed = copy.deepcopy(tap.result)
        cls.source = assess(cls.root, cls.pin, fixture=True, duration=15)

    def verify(self, result):
        return compare(self.root, self.pin, self.source, result, fixture=True)

    def test_pid_bound_full_tap_and_books(self):
        r = self.verify(self.observed)
        self.assertTrue(r["tap_archive_byte_parity"])
        self.assertTrue(r["tap_book_parity"])
        self.assertFalse(r["actual_live_observer_parity_verified"])
        self.assertFalse(r["http_sse_parity_verified"])

    def test_missing_message_rejected(self):
        r = copy.deepcopy(self.observed)
        r["messages"] -= 1
        with self.assertRaisesRegex(TapRejected, "TAP_ARCHIVE_MISMATCH"):
            self.verify(r)

    def test_same_message_count_different_stream_rejected(self):
        r = copy.deepcopy(self.observed)
        r["stream_sha256"] = "0" * 64
        with self.assertRaisesRegex(TapRejected, "TAP_ARCHIVE_MISMATCH"):
            self.verify(r)

    def test_book_divergence_rejected(self):
        r = copy.deepcopy(self.observed)
        r["book_sha256"]["BTC-USD"] = "0" * 64
        with self.assertRaisesRegex(TapRejected, "TAP_BOOK_MISMATCH"):
            self.verify(r)

    def test_short_checked_window_rejected(self):
        r = copy.deepcopy(self.observed)
        r["checked_state_span_ns"] = 0
        with self.assertRaisesRegex(TapRejected, "LIVE_SAMPLE_COVERAGE"):
            self.verify(r)
