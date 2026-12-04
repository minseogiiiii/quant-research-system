"""Actual loopback v36 gateway on full synthetic subprocess; no network feed."""
import io
import tempfile
import unittest
from pathlib import Path

from p0f3_http_sse import GatewayRejected, frame, ledger_match, run, verify_http_version
from v36_live_engine import LiveMarketEngine


class GatewayParityTests(unittest.TestCase):
    def test_complete_fixture_http_sse_and_eof(self):
        with tempfile.TemporaryDirectory() as folder:
            r = run(Path(folder).resolve() / "work", fixture=True)
        self.assertTrue(r["tap_archive_byte_parity"])
        self.assertTrue(r["gateway"]["publication_ledger_parity"])
        self.assertTrue(r["gateway"]["exact_http_version_parity"])
        self.assertTrue(r["gateway"]["eof_revocation_verified"])
        self.assertFalse(r["http_sse_parity_verified"])
        self.assertFalse(r["research_admitted"])
        for product in ("BTC-USD", "ETH-USD"):
            row = r["gateway"]["products"][product]
            self.assertTrue(row["post_eof_cursor_409"])
            self.assertGreaterEqual(row["matched_states"], 10)

    def test_versioned_http_envelope_matches_existing_gateway_contract(self):
        product, session = "BTC-USD", "a" * 32
        row = {
            "product": product,
            "session_id": session,
            "state_version": 1,
            "trading_enabled": False,
            "execution_authorized": False,
        }
        engine = LiveMarketEngine(mode="ARCHIVE_SIMULATION")
        with engine._cv:
            engine.status = "HEALTHY"
            engine.session_id = session
            engine.rows[product].append(row)
        envelope = engine.state_at_version(product, session, 1)
        self.assertNotIn("execution_authorized", envelope)
        verify_http_version(200, envelope, row, product, session)
        bad = (
            {**envelope, "execution_authorized": True},
            {**envelope, "trading_enabled": True},
            {**envelope, "product": "ETH-USD"},
            {**envelope, "state": {**row, "state_version": 2}},
        )
        for mutated in bad:
            with self.subTest(mutated=mutated), self.assertRaisesRegex(
                GatewayRejected, "HTTP_VERSION_PARITY"
            ):
                verify_http_version(200, mutated, row, product, session)
        unsafe = {**row, "execution_authorized": True}
        with self.assertRaisesRegex(GatewayRejected, "HTTP_VERSION_PARITY"):
            verify_http_version(
                200, {**envelope, "state": unsafe}, unsafe, product, session
            )

    def test_version_ledger_rejects_omission_and_changed_payload(self):
        published = [(1, "a"), (3, "b"), (5, "c")]
        ledger_match(published, [(3, "b"), (5, "c")])
        for bad in ([(1, "a"), (5, "c")], [(3, "x"), (5, "c")]):
            with self.assertRaisesRegex(GatewayRejected, "PUBLICATION_LEDGER"):
                ledger_match(published, bad)

    def test_duplicate_sse_field_rejected(self):
        with self.assertRaisesRegex(GatewayRejected, "SSE_DUPLICATE_FIELD"):
            frame(io.BytesIO(b"event: state\nevent: state\ndata: {}\n\n"))

    def test_truncated_sse_rejected(self):
        with self.assertRaisesRegex(GatewayRejected, "SSE_TRUNCATED"):
            frame(io.BytesIO(b"event: state\ndata: {}\n"))
