"""Independent audit of actual subprocess archives and repinned negative controls."""
import hashlib
import json
import unittest

import test_p0e_quarantine_collector as fixture
from audit_soak import SoakAuditError, audit
from p0e4_quarantine_audit import verify
from v35_archive_ingress import ArchiveRejected, verify_capture


class IndependentQuarantineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.capture = fixture.QuarantineCollectorTests()
        cls.capture.setUp()
        cls.addClassCleanup(cls.capture.doCleanups)
        cls.root, cls.m = cls.capture.exercise("duplicate")
        cls.path = cls.root / "manifest.json"
        cls.original = cls.path.read_bytes()
        cls.pin = hashlib.sha256(cls.original).hexdigest()

    def tearDown(self):
        self.path.write_bytes(self.original)

    def repin(self, changes):
        m = json.loads(self.original)
        changes(m)
        raw = json.dumps(m).encode()
        self.path.write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def test_three_independent_replays_and_raw_receipt(self):
        r = verify(self.root, self.pin, fixture=True)
        self.assertEqual(r["epochs"], 2)
        self.assertEqual(len(r["rejected_raw_receipts"]), 1)
        self.assertTrue(r["three_replay_parity"])
        self.assertTrue(r["permanent_ingress_denial"])
        self.assertFalse(r["research_admitted"])

    def test_wrong_pin(self):
        with self.assertRaisesRegex(ValueError, "FILE_PIN"):
            verify(self.root, "0" * 64, fixture=True)

    def test_raw_tamper(self):
        p = self.root / self.m["connections"][0]["rejected_raw_receipt"]["file"]
        raw = p.read_bytes()
        try:
            p.write_bytes(raw + b" ")
            with self.assertRaisesRegex(ValueError, "FILE_PIN"):
                verify(self.root, self.pin, fixture=True)
        finally:
            p.write_bytes(raw)

    def test_duplicate_receipt_repin_does_not_hide_contradiction(self):
        pin = self.repin(lambda m: m["connections"][0][
            "duplicate_snapshot_receipt"].update(sequence=999))
        with self.assertRaisesRegex(ValueError, "DUPLICATE_RECEIPT"):
            verify(self.root, pin, fixture=True)

    def test_unknown_unsealed_file_rejected(self):
        p = self.root / "chunks/chunk_99999_conn_001.jsonl.partial"
        p.write_bytes(b"unsealed")
        try:
            with self.assertRaisesRegex(SoakAuditError, "Missing/unlisted chunk"):
                verify(self.root, self.pin, fixture=True)
        finally:
            p.unlink()

    def test_relabeling_cannot_promote_even_with_new_pin(self):
        pin = self.repin(lambda m: m.update(
            synthetic_fixture=False, synthetic_fixture_never_admit=False,
            source_authentication="PUBLIC_WEBSOCKET_NO_SIGNED_EXCHANGE_ATTESTATION",
            ready_for_research=True,
            status="CAPTURE_COMPLETED_NO_GAPS_UNVERIFIED_MARKET_TRUTH",
        ))
        with self.assertRaisesRegex(ArchiveRejected, "P0E_PERMANENT_QUARANTINE"):
            verify_capture(self.root, pin)
        with self.assertRaisesRegex(SoakAuditError, "P0E permanent quarantine"):
            audit(self.root)

    def test_variant_marker_cannot_be_removed_to_admit(self):
        pin = self.repin(lambda m: m.pop("production_candidate_never_admit"))
        with self.assertRaisesRegex(ArchiveRejected, "P0E_PERMANENT_QUARANTINE"):
            verify_capture(self.root, pin)
        with self.assertRaisesRegex(SoakAuditError, "P0E permanent quarantine"):
            audit(self.root)

    def test_fixture_mode_is_explicit(self):
        with self.assertRaisesRegex(ValueError, "SOURCE_MODE"):
            verify(self.root, self.pin, fixture=False)
