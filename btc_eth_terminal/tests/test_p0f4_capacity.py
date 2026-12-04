import unittest

from p0f4_capacity import SourceLedger, capacity, f3_projection
from p0f4_offline_policy import PolicyRejected


class CapacityTests(unittest.TestCase):
    def test_effective_plan_never_inherits_larger_disk_allocation(self):
        limits = capacity()
        self.assertEqual(limits["total_encoded_line_bytes"], 500_000_000)
        self.assertEqual(limits["total_raw_frame_bytes"], 500_000_000)
        self.assertEqual(limits["encoded_line_bytes"], 9_000_000)
        self.assertEqual(limits["messages"], 200_000)
        self.assertEqual(limits["sse_burst_rows"], 64)
        self.assertEqual(limits["sse_recent_states_per_product"], 256)
        self.assertEqual(limits["sse_max_connection_seconds"], 300)
        baseline = f3_projection()
        self.assertEqual(baseline["projected_encoded_line_bytes"], 455_518_628)
        self.assertEqual(baseline["encoded_line_headroom_bytes"], 44_481_372)
        self.assertTrue(baseline["extrapolation_only"])
        self.assertFalse(baseline["live_30m_approved"])

    def test_200k_synthetic_events_exact_limit_then_overflow(self):
        ledger = SourceLedger()
        # Counters only; does not allocate/copy 500 MB or simulate wall time.
        for _ in range(200_000):
            ledger.accept(1234, 2500)
        self.assertEqual(
            ledger.seal(),
            {
                "messages": 200_000,
                "raw_frame_bytes": 246_800_000,
                "encoded_line_bytes": 500_000_000,
                "live_capture_approved": False,
            },
        )
        with self.assertRaisesRegex(PolicyRejected, "ENVELOPE_MESSAGES"):
            ledger.accept(1, 2)
        self.assertEqual(ledger.messages, 200_000)
        with self.assertRaisesRegex(PolicyRejected, "ENVELOPE_SEAL_DENIED"):
            ledger.seal()

    def test_burst_encoded_only_exhaustion_irreversibly_quarantines(self):
        ledger = SourceLedger()
        for _ in range(55):
            ledger.accept(1_000_000, 9_000_000)
        ledger.accept(1, 5_000_000)
        with self.assertRaisesRegex(PolicyRejected, "ENVELOPE_LINE_TOTAL"):
            ledger.accept(1, 2)
        with self.assertRaisesRegex(PolicyRejected, "ENVELOPE_ALREADY_REJECTED"):
            ledger.accept(1, 2)
        self.assertEqual(ledger.line_bytes, 500_000_000)

    def test_short_raw_cap_remains_independent(self):
        ledger = SourceLedger(15)
        for _ in range(37):
            ledger.accept(8_000_000, 8_500_000)
        ledger.accept(4_000_000, 5_000_000)
        self.assertEqual(ledger.seal()["raw_frame_bytes"], 300_000_000)
        with self.assertRaisesRegex(PolicyRejected, "ENVELOPE_RAW_TOTAL"):
            ledger.accept(1, 2)

    def test_malformed_input_or_oversized_frame_never_updates_counters(self):
        for wire, encoded, reason in (
            (True, 100, "ENVELOPE_RAW_FRAME"),
            (20, 20, "ENVELOPE_RAW_FRAME"),
            (10, 9_000_001, "ENVELOPE_LINE"),
            (1, 1, "ENVELOPE_LINE"),
        ):
            with (
                self.subTest(wire=wire, encoded=encoded),
                self.assertRaisesRegex(
                    PolicyRejected,
                    reason,
                ),
            ):
                ledger = SourceLedger()
                try:
                    ledger.accept(wire, encoded)
                finally:
                    self.assertEqual(ledger.messages, 0)
                    self.assertEqual(ledger.line_bytes, 0)
