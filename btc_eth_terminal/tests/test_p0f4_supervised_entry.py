"""Test the composed entry without starting a Coinbase connection."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from p0f4_offline_policy import PolicyRejected
from p0f4_receiver_scope import reserve_receiver_scope
from p0f4_segmented_fixture import SegmentedTap
from p0f4_supervised_entry import (
    COLLECTOR_REL,
    assemble_receipt,
    capture_owned,
    run_once,
    verify_checkout,
)
from test_p0f4_receiver_scope import PIN, make_reservation

REPO = Path(__file__).resolve().parents[2]


def run_git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root).strip()


class EntryTests(unittest.TestCase):
    def test_exact_checkout_detects_mutations_and_extra_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            collector = repo / COLLECTOR_REL
            collector.parent.mkdir(parents=True)
            collector.write_text("// coherent runtime\n")
            empty = repo / "btc_eth_terminal/backend/__init__.py"
            empty.parent.mkdir()
            empty.touch()
            run_git(repo, "init", "-q")
            run_git(repo, "add", ".")
            run_git(
                repo,
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                "commit",
                "-qm",
                "test checkout",
            )
            head = run_git(repo, "rev-parse", "HEAD").decode()
            self.assertEqual(len(verify_checkout(repo, head)), 64)
            collector.write_text("// changed\n")
            with self.assertRaisesRegex(PolicyRejected, "ENTRY_TRACKED_BYTES"):
                verify_checkout(repo, head)
            collector.write_text("// coherent runtime\n")
            (empty.parent / "shadow.py").write_text("pass\n")
            with self.assertRaisesRegex(PolicyRejected, "ENTRY_CODE_INVENTORY"):
                verify_checkout(repo, head)

    def test_no_scope_or_wrong_evidence_never_reaches_capture(self):
        approved = make_reservation()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("p0f4_supervised_entry.capture_owned") as capture,
            patch(
                "p0f4_supervised_entry.build_entry_evidence", return_value="f" * 64
            ) as evidence,
        ):
            root = Path(tmp)
            args = {
                "ledger": root,
                "observed": approved.envelope,
                "f3_zip": b"",
                "f4_zip": b"",
                "gateway_zip": b"",
            }
            with self.assertRaisesRegex(PolicyRejected, "ENTRY_NO_SCOPE"):
                run_once(REPO, root / "work", REPO, approved=None, **args)
            evidence.assert_not_called()
            with self.assertRaisesRegex(PolicyRejected, "ATTEMPT_PROVENANCE"):
                run_once(REPO, root / "work", REPO, approved=approved, **args)
            capture.assert_not_called()
            self.assertEqual(list(root.iterdir()), [])

    def test_started_failure_never_retries(self):
        approved = make_reservation()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("p0f4_supervised_entry.build_entry_evidence", return_value=PIN),
            patch(
                "p0f4_supervised_entry.capture_owned",
                side_effect=PolicyRejected("FAILED"),
            ) as capture,
        ):
            root = Path(tmp)
            args = {
                "ledger": root,
                "approved": approved,
                "observed": approved.envelope,
                "f3_zip": b"",
                "f4_zip": b"",
                "gateway_zip": b"",
            }
            with self.assertRaisesRegex(PolicyRejected, "FAILED"):
                run_once(REPO, root / "work", REPO, **args)
            with self.assertRaisesRegex(PolicyRejected, "ALREADY_CONSUMED"):
                run_once(REPO, root / "work", REPO, **args)
            capture.assert_called_once()

    def test_native_failed_entry_with_closed_local_socket_never_admits(self):
        class ClosingTap(SegmentedTap):
            def prepare(self, work):
                endpoint = super().prepare(work)
                self.listener.close()
                return endpoint

        approved = make_reservation()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("p0f4_supervised_entry.SegmentedTap", ClosingTap),
        ):
            folder = Path(tmp).resolve()
            raw = reserve_receiver_scope(
                folder, approved, approved.envelope, runtime_receipt_sha=PIN
            )
            with self.assertRaisesRegex(PolicyRejected, "ENTRY_ATTEMPT_FAILED"):
                capture_owned(REPO, folder / "failed", raw)
            for manifest in folder.glob("failed/soak_evidence/*/manifest.json"):
                candidate = json.loads(manifest.read_bytes())
                self.assertEqual(candidate["messages"], 0)
                self.assertFalse(candidate["ready_for_research"])

    def test_public_receipt_requires_all_independent_witnesses(self):
        pin = "a" * 64
        windows = {
            "production_window_lease_verified": True,
            "eof_revocation_verified": True,
            "windows": 7,
            "bounded_gateway_lease": {"peers": 14},
            "matched_receipts": {"BTC-USD": 50, "ETH-USD": 50},
        }
        source = {
            "witness": {"manifest_sha256": pin, "three_replay_parity": True},
            "observer": {
                "tap_archive_byte_parity": True,
                "tap_book_parity": True,
                "sealed_stream_sha256": "e" * 64,
                "tap": {"messages": 70, "bytes": 2000},
            },
            "coverage": {"receiver_ready_span_ns": 1800 * 10**9},
        }
        supervisor = {"process": {"session_empty_after_wait": True}}
        self.assertEqual(
            assemble_receipt(pin, windows, source, supervisor)["windows"], 7
        )
        with self.assertRaisesRegex(PolicyRejected, "ENTRY_FINAL_WITNESS"):
            assemble_receipt(
                pin, windows | {"eof_revocation_verified": False}, source, supervisor
            )
