"""Fail-closed and boundary probes; CI also exercises the genuine ZIP pair."""

import unittest
from unittest.mock import patch

from p0f4_30m_preflight import (
    F4_ATTEMPT,
    F4_COMMIT,
    F4_RUN,
    F4_ZIP,
    check_preflight,
    contract,
)
from p0f4_offline_policy import PolicyRejected
from q293_long_policy import DISK_RESERVE, GIB, budgets

DISK_MIN = DISK_RESERVE + budgets(1800)[1] + GIB


class PreflightTests(unittest.TestCase):
    def test_fixed_plan_uses_strictest_source_limits_and_never_authorizes(self):
        plan = contract(DISK_MIN)
        self.assertEqual(
            (plan["duration_seconds"], plan["process_deadline_seconds"]), (1800, 1875)
        )
        self.assertEqual(
            plan["sse_windows_start_duration_seconds"],
            [(30 + 260 * i, 240 if i < 6 else 120) for i in range(7)],
        )
        self.assertEqual(
            (plan["raw_capture_limit_bytes"], plan["encoded_jsonl_limit_bytes"]),
            (500_000_000,) * 2,
        )
        self.assertEqual(
            (plan["message_limit"], plan["max_encoded_line_bytes"]),
            (200_000, 9_000_000),
        )
        self.assertEqual(
            (plan["max_sse_burst"], plan["max_sse_recent_states_per_product"]),
            (64, 256),
        )
        self.assertEqual(plan["max_reconnects"], 0)
        self.assertEqual(plan["max_attempts_per_authorization"], 1)
        self.assertEqual(plan["gateway_bind"], "127.0.0.1")
        for flag in (
            "live_30m_approved",
            "five_hour_approved",
            "orders_enabled",
            "market_data_collected",
            "research_admitted",
        ):
            self.assertIs(plan[flag], False)

    def test_host_disk_rejected_at_one_byte_below_minimum(self):
        with self.assertRaisesRegex(PolicyRejected, "DISK_PREFLIGHT"):
            check_preflight(b"not_read", b"not_read", disk_free_bytes=DISK_MIN - 1)

    def test_f3_zip_pin_before_f4(self):
        with self.assertRaisesRegex(PolicyRejected, "F3_ARTIFACT_PIN"):
            check_preflight(b"bad F3", b"bad F4", disk_free_bytes=DISK_MIN)

    def test_f4_zip_pin_after_f3(self):
        with (
            patch("p0f4_30m_preflight.f3_archive"),
            self.assertRaisesRegex(PolicyRejected, "RECEIPT_ZIP_PIN"),
        ):
            check_preflight(b"F3 validation stub", b"bad F4", disk_free_bytes=DISK_MIN)

    def test_joint_evidence_pins_and_window_mismatch(self):
        with (
            patch("p0f4_30m_preflight.f3_archive") as f3,
            patch(
                "p0f4_30m_preflight.verify_fixture_zip", return_value={"windows": 7}
            ) as f4,
        ):
            report = check_preflight(b"one", b"two", disk_free_bytes=DISK_MIN)
            f3.assert_called_once_with(b"one")
            f4.assert_called_once_with(
                b"two",
                zip_sha=F4_ZIP,
                source_sha=F4_COMMIT,
                run_id=F4_RUN,
                run_attempt=F4_ATTEMPT,
            )
            self.assertEqual(
                report["status"], "PREREQUISITE_EVIDENCE_VERIFIED_NO_LAUNCH"
            )
            self.assertTrue(report["f3_capacity_reference"]["extrapolation_only"])
            f4.return_value = {"windows": 6}
            with self.assertRaisesRegex(PolicyRejected, "PRECHECK_WINDOWS"):
                check_preflight(b"one", b"two", disk_free_bytes=DISK_MIN)
