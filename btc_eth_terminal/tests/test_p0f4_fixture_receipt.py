import hashlib
import io
import json
import unittest
import zipfile

from p0f4_fixture_receipt import (
    FALSE_FLAGS,
    RECEIPT_NAME,
    SCHEMA,
    TRUE_FLAGS,
    encode_receipt,
    verify_fixture_zip,
)
from p0f4_offline_policy import NS, PolicyRejected

IDENTITY = {"source_sha": "a" * 40, "run_id": 33, "run_attempt": 1}


def receipt():
    return {
        **IDENTITY,
        **dict.fromkeys(FALSE_FLAGS, False),
        **dict.fromkeys(TRUE_FLAGS, True),
        "schema": SCHEMA,
        "windows": 7,
        "matched_receipts": {"BTC-USD": 21, "ETH-USD": 21},
        "receiver_ready_span_ns": 40 * NS,
        "sealed_line_bytes": 150_000,
        "sealed_messages": 324,
        "archive_manifest_sha": "a" * 64,
        "tap_byte_sha": "b" * 64,
        "sample_sha": "c" * 64,
        "sample_count": 160,
        "peak_rss_bytes": 128_000_000,
    }


def wrap(data, extra=False):
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(RECEIPT_NAME, json.dumps(data))
        if extra:
            z.writestr("unexpected.json", "{}")
    return blob.getvalue()


def verify(raw, **changes):
    args = {"zip_sha": hashlib.sha256(raw).hexdigest(), **IDENTITY, **changes}
    return verify_fixture_zip(raw, **args)


class ReceiptTests(unittest.TestCase):
    def test_fixture_receipt_cannot_authorize_live(self):
        r = verify(wrap(receipt()))
        self.assertTrue(r["synthetic"])
        self.assertFalse(r["live_30m_approved"])

    def test_encoder_consumes_nested_archive_witness_contract(self):
        # Mirrors assess() and the compound fixture result: manifest pin
        # lives only on the independently verified nested archive witness.
        d = receipt()
        source = {
            "research_admitted": False,
            "five_hour_approved": False,
            "orders_enabled": False,
            "coverage": {
                "receiver_ready_span_ns": d["receiver_ready_span_ns"],
            },
            "witness": {
                "source_kind": "SYNTHETIC_TEST_ONLY",
                "permanent_ingress_denial": True,
                "manifest_sha256": d["archive_manifest_sha"],
                "three_replay_parity": True,
            },
        }
        assembled = {
            "source": source,
            "segments": {
                "windows": 7,
                "matched_receipts": d["matched_receipts"],
                "live_30m_approved": False,
                "orders_enabled": False,
                "fixture_wall_clock_verified": True,
                "eof_revocation_verified": True,
            },
            "archive": {
                "tap_archive_byte_parity": True,
                "tap": {
                    "stream_sha256": d["tap_byte_sha"],
                    "bytes": d["sealed_line_bytes"],
                    "messages": d["sealed_messages"],
                },
            },
            "process": {
                "fixture_process_witness": {
                    "session_empty_after_wait": True,
                    "sample_sha256": d["sample_sha"],
                    "sample_count": d["sample_count"],
                    "peak_tree_rss_bytes": d["peak_rss_bytes"],
                }
            },
        }
        raw = encode_receipt(assembled, **IDENTITY)
        self.assertEqual(json.loads(raw), d)
        self.assertEqual(verify(wrap(json.loads(raw))), d)
        source["witness"].pop("manifest_sha256")
        with self.assertRaisesRegex(KeyError, "manifest_sha256"):
            encode_receipt(assembled, **IDENTITY)

    def test_reject_wrong_identity_and_zip_inventory_before_use(self):
        raw = wrap(receipt())
        for reason, mutation in (
            ("ZIP_PIN", {"zip_sha": "f" * 64}),
            ("RECEIPT_COMMIT", {"source_sha": "b" * 40}),
            ("RECEIPT_RUN", {"run_id": 44}),
            ("RECEIPT_ATTEMPT", {"run_attempt": 2}),
        ):
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(PolicyRejected, reason),
            ):
                verify(raw, **mutation)
        with self.assertRaisesRegex(PolicyRejected, "ZIP_INVENTORY"):
            verify(wrap(receipt(), extra=True))

    def test_reject_future_scope_missing_product_and_boolean_integer(self):
        for changes, reason in (
            ({"raw_included": True}, "RECEIPT_FLAGS"),
            ({"five_hour_approved": True}, "RECEIPT_FLAGS"),
            ({"matched_receipts": {"BTC-USD": 20}}, "RECEIPT_PRODUCTS"),
            ({"run_attempt": True}, "RECEIPT_ATTEMPT"),
            ({"unknown": "raw"}, "RECEIPT_SCHEMA"),
        ):
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(PolicyRejected, reason),
            ):
                verify(wrap({**receipt(), **changes}))
