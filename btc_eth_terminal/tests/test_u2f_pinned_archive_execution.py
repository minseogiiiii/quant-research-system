"""Sealed synthetic archive integration; no actual venue provenance claimed."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_f4_depth_buckets_archive import BASE, stamp, write_archive
from test_u2d_f7_execution_evidence import fixture
from u2f_pinned_archive_execution import run


def seal(root):
    write_archive(root)
    rows, policy = fixture()
    packets = []
    for seq, t, wire in rows:
        t += BASE
        if seq == 0:
            wire["events"].append({
                "type": "snapshot", "product_id": "ETH-USD",
                "updates": [
                    {"side": "bid", "price_level": "20", "new_quantity": "10"},
                    {"side": "offer", "price_level": "21", "new_quantity": "10"},
                ],
            })
        wire.update(sequence_num=seq, timestamp=stamp(t))
        for event in wire["events"]:
            for update in event["updates"]:
                update["event_time"] = stamp(t)
        raw = json.dumps(wire, separators=(",", ":"))
        packets.append({
            "connection_id": 0, "received_utc": stamp(t),
            "local_monotonic_ns": str(seq + 1), "raw_text": raw,
            "sha256": hashlib.sha256(raw.encode()).hexdigest(),
        })
    blob = b"".join((json.dumps(p) + "\n").encode() for p in packets)
    path = root / "manifest.json"
    manifest = json.loads(path.read_bytes())
    chunk = manifest["chunks"][0]
    (root / chunk["file"]).write_bytes(blob)
    raw_bytes = sum(len(p["raw_text"].encode()) for p in packets)
    chunk.update(
        messages=len(packets), archived_line_bytes=len(blob),
        raw_text_bytes=raw_bytes, archive_sha256=hashlib.sha256(blob).hexdigest(),
        first_sequence=0, last_sequence=len(packets) - 1,
        first_received_utc=packets[0]["received_utc"],
        last_received_utc=packets[-1]["received_utc"],
    )
    manifest["connections"][0].update(
        messages=len(packets), last_sequence=len(packets) - 1,
        updates={"BTC-USD": len(packets) - 1, "ETH-USD": 0},
    )
    manifest.update(
        messages=len(packets), bytes=raw_bytes, synthetic_fixture=True,
        synthetic_fixture_never_admit=True,
    )
    raw = json.dumps(manifest).encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest(), policy


class ArchiveExecutionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.pin, self.policy = seal(self.root)

    def run_fixture(self, pin=None):
        return run(
            self.root, self.pin if pin is None else pin, "BTC-USD",
            self.policy, fixture=True,
        )

    def test_actual_archive_to_execution(self):
        before = (self.root / "manifest.json").read_bytes()
        result = self.run_fixture()
        self.assertEqual(result["source_kind"], "SYNTHETIC_TEST_ONLY")
        self.assertEqual(result["source_messages"], 9)
        self.assertTrue(result["independent_packet_parser_parity"])
        self.assertTrue(result["execution"]["f7_accounting_parity"])
        self.assertEqual(result["execution"]["bars"]["fills"], 2)
        for key in (
            "research_admitted", "source_authentication_verified",
            "oos_approved", "executable_alpha_verified", "orders_enabled",
        ):
            self.assertFalse(result[key])
        self.assertEqual(before, (self.root / "manifest.json").read_bytes())

    def test_wrong_pin(self):
        with self.assertRaisesRegex(ValueError, "MANIFEST_PIN"):
            self.run_fixture("0" * 64)

    def test_fixture_cannot_be_labeled_archive(self):
        with self.assertRaisesRegex(ValueError, "FIXTURE_LABEL"):
            run(self.root, self.pin, "BTC-USD", self.policy)

    def test_chunk_mutation(self):
        chunk = next((self.root / "chunks").glob("*.jsonl"))
        chunk.write_bytes(chunk.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "CHUNK_HASH_OR_LENGTH_MISMATCH"):
            self.run_fixture()

    def test_quarantine_even_if_repinned(self):
        path = self.root / "manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["ready_for_research"] = False
        raw = json.dumps(manifest).encode()
        path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "SINGLE_ADMITTED_EPOCH"):
            self.run_fixture(hashlib.sha256(raw).hexdigest())

    def test_independent_reader_mismatch(self):
        from f5_independent_clock import read_independent

        def changed(root, manifest):
            for seq, t, wire in read_independent(root, manifest):
                yield seq, t, {**wire, "ignored_test_field": True}

        with (
            patch("u2f_pinned_archive_execution.read_independent", changed),
            self.assertRaisesRegex(ValueError, "SOURCE_REPEAT_MISMATCH"),
        ):
            self.run_fixture()

    def test_opt_in_receiver_witness_keeps_legacy_receipt_unchanged(self):
        original = self.run_fixture()
        augmented = run(
            self.root, self.pin, "BTC-USD", self.policy,
            fixture=True, receiver_clock_witness=True,
        )
        clock = augmented["execution"].pop("receiver_clock_witness")
        self.assertEqual(augmented, original)
        returns = original["execution"]["bars"]["timestamps"]
        self.assertEqual(clock["grid_points"], len(returns) + 1)
        self.assertGreater(clock["grid_points_tied_to_packet_receive_ms"], 0)
        self.assertTrue(clock["strictly_pre_packet_receiver_cursor_verified"])
        self.assertFalse(clock["processing_or_publication_availability_verified"])
        self.assertFalse(clock["external_source_clock_attested"])
        self.assertFalse(clock["point_in_time_labels_verified"])

    def test_receiver_witness_rejects_inclusive_tie_and_missing_grid_coverage(self):
        from u2d_f7_execution_evidence import project

        for mode, code in (("TIE", "RECEIVER_CLOCK_CURSOR"),
                           ("COVERAGE", "RECEIVER_CLOCK_COVERAGE")):
            def corrupt(*args, mode=mode, **kwargs):
                result = project(*args, **kwargs)
                sources = kwargs["grid_sources"]
                if mode == "TIE":
                    t, _, _ = sources[0]
                    sources[0] = (t, 0, t)
                else:
                    del sources[-1]
                return result

            with (
                self.subTest(mode=mode),
                patch("u2d_f7_execution_evidence.project", corrupt),
                self.assertRaisesRegex(ValueError, code),
            ):
                run(
                    self.root, self.pin, "BTC-USD", self.policy, fixture=True,
                    receiver_clock_witness=True,
                )
