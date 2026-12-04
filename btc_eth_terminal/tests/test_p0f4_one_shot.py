import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from p0f4_offline_policy import PolicyRejected
from p0f4_one_shot import (
    DEVELOPMENT_REF,
    REPOSITORY,
    Envelope,
    Reservation,
    consume_once,
)

ENVELOPE = Envelope(REPOSITORY, DEVELOPMENT_REF, "a" * 40, 200, 1)
PIN = "b" * 64
SCOPE = Reservation("c" * 64, ENVELOPE, PIN, 100, 200)


class OneShotTests(unittest.TestCase):
    def test_consume_is_persistent_and_no_launch_authority_is_issued(self):
        with tempfile.TemporaryDirectory() as temp:
            ledger = Path(temp)
            result = consume_once(
                ledger, SCOPE, ENVELOPE, runtime_receipt_sha=PIN, now_s=100
            )
            self.assertEqual(
                result,
                {
                    "reservation_consumed": True,
                    "max_attempts": 1,
                    "launch_authorized": False,
                },
            )
            self.assertEqual(
                {p.name for p in ledger.iterdir()},
                {SCOPE.scope_id + ".consumed", "run-200.consumed"},
            )
            self.assertTrue(
                all(p.stat().st_mode & 0o777 == 0o600 for p in ledger.iterdir())
            )
            with self.assertRaisesRegex(PolicyRejected, "ALREADY_CONSUMED"):
                consume_once(
                    ledger, SCOPE, ENVELOPE, runtime_receipt_sha=PIN, now_s=199
                )

    def test_rerun_source_scope_time_and_evidence_mismatch_do_not_consume(self):
        with tempfile.TemporaryDirectory() as temp:
            ledger = Path(temp)
            for fixed, observed, sha, now, reason in (
                (SCOPE, replace(ENVELOPE, run_attempt=2), PIN, 100, "RUN_ATTEMPT"),
                (
                    SCOPE,
                    replace(ENVELOPE, head_sha="e" * 40),
                    PIN,
                    100,
                    "WRONG_RUN_OR_SOURCE",
                ),
                (SCOPE, replace(ENVELOPE, run_id=201), PIN, 100, "WRONG_RUN_OR_SOURCE"),
                (SCOPE, ENVELOPE, "f" * 64, 100, "PROVENANCE"),
                (SCOPE, ENVELOPE, PIN, 200, "EXPIRED_OR_EARLY"),
                (SCOPE, ENVELOPE, PIN, 99, "EXPIRED_OR_EARLY"),
                (replace(SCOPE, duration_s=18000), ENVELOPE, PIN, 100, "SCOPE"),
                (replace(SCOPE, orders_enabled=True), ENVELOPE, PIN, 100, "SCOPE"),
                (replace(SCOPE, max_reconnects=1), ENVELOPE, PIN, 100, "SCOPE"),
            ):
                with (
                    self.subTest(reason=reason),
                    self.assertRaisesRegex(PolicyRejected, reason),
                ):
                    consume_once(
                        ledger, fixed, observed, runtime_receipt_sha=sha, now_s=now
                    )
            self.assertEqual(list(ledger.iterdir()), [])

    def test_ambiguous_storage_failure_burns_reservation(self):
        with tempfile.TemporaryDirectory() as temp:
            ledger = Path(temp)
            with (
                patch("p0f4_one_shot.os.fsync", side_effect=OSError("disk failure")),
                self.assertRaisesRegex(OSError, "disk failure"),
            ):
                consume_once(
                    ledger, SCOPE, ENVELOPE, runtime_receipt_sha=PIN, now_s=100
                )
            with self.assertRaisesRegex(PolicyRejected, "ALREADY_CONSUMED"):
                consume_once(
                    ledger, SCOPE, ENVELOPE, runtime_receipt_sha=PIN, now_s=100
                )

    def test_new_scope_cannot_reuse_run_and_new_run_cannot_reuse_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            ledger = Path(temp)
            consume_once(ledger, SCOPE, ENVELOPE, runtime_receipt_sha=PIN, now_s=100)
            alternatives = (
                (replace(SCOPE, scope_id="d" * 64), ENVELOPE),
                (
                    replace(SCOPE, envelope=replace(ENVELOPE, run_id=201)),
                    replace(ENVELOPE, run_id=201),
                ),
            )
            for scope, envelope in alternatives:
                with self.assertRaisesRegex(PolicyRejected, "ALREADY_CONSUMED"):
                    consume_once(
                        ledger, scope, envelope, runtime_receipt_sha=PIN, now_s=100
                    )

    def test_racing_workers_consume_at_most_one_reservation(self):
        with tempfile.TemporaryDirectory() as temp:
            ledger = Path(temp)

            def invoke(_):
                try:
                    return consume_once(
                        ledger, SCOPE, ENVELOPE, runtime_receipt_sha=PIN, now_s=100
                    )["reservation_consumed"]
                except PolicyRejected as exc:
                    self.assertIn("ALREADY_CONSUMED", str(exc))
                    return False

            with ThreadPoolExecutor(max_workers=8) as pool:
                self.assertEqual(sum(pool.map(invoke, range(16))), 1)

    def test_open_or_aliased_ledger_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            parent = Path(temp)
            ledger = parent / "ledger"
            ledger.mkdir(mode=0o755)
            with self.assertRaisesRegex(PolicyRejected, "LEDGER_PRIVATE"):
                consume_once(
                    ledger, SCOPE, ENVELOPE, runtime_receipt_sha=PIN, now_s=100
                )
            alias = parent / "alias"
            alias.symlink_to(ledger)
            with self.assertRaisesRegex(PolicyRejected, "LEDGER_PATH"):
                consume_once(alias, SCOPE, ENVELOPE, runtime_receipt_sha=PIN, now_s=100)
