import copy
import hashlib
import unittest
from unittest.mock import patch

from p0f3_http_sse import MAX_STREAM_BYTES
from p0f4_offline_policy import NS, WINDOW_SLOTS, PolicyRejected
from p0f4_segment_ledger import verify_segment_prefix, verify_segments
from p0f4_supervised_gateway import SupervisedGateway, SupervisedSchedule


def receipts():
    out = []
    for i, (offset, duration) in enumerate(WINDOW_SLOTS):
        products = {}
        for j, product in enumerate(("BTC-USD", "ETH-USD")):
            versions = [20 * i + 1 + j, 20 * i + 3 + j, 20 * i + 5 + j]
            rows = [(v, hashlib.sha256(str(v).encode()).hexdigest()) for v in versions]
            products[product] = {
                "open_version": versions[0], "close_version": versions[-1],
                "published": rows[:], "sse": rows[:], "http": rows[:], "sse_bytes": 500,
            }
        out.append({
            "index": i, "session_before": "a" * 32, "session_after": "a" * 32,
            "source_healthy_before": True, "source_healthy_after": True,
            "orders_enabled": False, "opened_ns": offset * NS,
            "closed_ns": (offset + duration) * NS,
            "drained_ns": (offset + duration + 1) * NS, "active_streams_after": 0,
            "products": products,
        })
    return out


class SegmentLedgerTests(unittest.TestCase):
    def test_all_windows_match_including_intentional_reconnect_gaps(self):
        result = verify_segments(receipts())
        self.assertEqual(result["windows"], 7)
        self.assertEqual(result["planned_observation_seconds"], 1560)
        self.assertEqual(result["matched_receipts"], {"BTC-USD": 21, "ETH-USD": 21})
        self.assertFalse(result["continuous_sse_verified"])
        self.assertFalse(result["live_30m_approved"])

    def test_prefix_counts_never_qualify_full_run_and_keep_real_cutoff(self):
        evidence = receipts()[:6]
        self.assertEqual(
            verify_segment_prefix(evidence), {"BTC-USD": 18, "ETH-USD": 18}
        )
        with self.assertRaisesRegex(PolicyRejected, "SEGMENT_COUNT"):
            verify_segments(evidence)
        evidence[-1]["drained_ns"] = WINDOW_SLOTS[6][0] * NS + 1
        with self.assertRaisesRegex(PolicyRejected, "SEGMENT_DRAIN_TIME"):
            verify_segment_prefix(evidence)

    def test_supervised_coordinator_stops_after_a_mismatched_window(self):
        gateway = SupervisedGateway()
        gateway.schedule = SupervisedSchedule(1, "a" * 32)
        gateway.ready.set()
        rows = receipts()
        for w in rows:
            for key in ("opened_ns", "closed_ns", "drained_ns"):
                w[key] += 1
        btc = rows[1]["products"]["BTC-USD"]["http"]
        btc[1] = (btc[1][0], "f" * 64)
        with patch.object(gateway, "take_window", side_effect=rows) as take:
            gateway.coordinate()
        self.assertEqual(take.call_count, 2)
        self.assertEqual(len(gateway.windows), 1)
        self.assertFalse(gateway.complete.is_set())
        with self.assertRaisesRegex(PolicyRejected, "SEGMENT_EXACT_PARITY"):
            gateway.checkpoint()

    def test_dropped_row_and_valid_but_changed_digest_fail(self):
        for ingress in ("http", "sse"):
            fixture = receipts()
            row = fixture[2]["products"]["ETH-USD"]
            del row[ingress][1]
            with self.subTest(ingress=ingress), self.assertRaisesRegex(
                PolicyRejected, "SEGMENT_EXACT_PARITY",
            ):
                verify_segments(fixture)
        fixture = receipts()
        row = fixture[0]["products"]["BTC-USD"]
        row["http"][1] = (row["http"][1][0], "f" * 64)
        with self.assertRaisesRegex(PolicyRejected, "SEGMENT_EXACT_PARITY"):
            verify_segments(fixture)

    def test_matching_omission_in_all_three_ledgers_still_fails_endpoint(self):
        fixture = receipts()
        row = fixture[0]["products"]["BTC-USD"]
        for field in ("published", "sse", "http"):
            del row[field][0]
        with self.assertRaisesRegex(PolicyRejected, "SEGMENT_OPEN_ANCHOR"):
            verify_segments(fixture)

    def test_reject_source_drift_cleanup_lag_and_malformed_bounds(self):
        mutations = (
            ("session_after", "b" * 32, "SOURCE_SESSION"),
            ("source_healthy_after", False, "SOURCE_HEALTH"),
            ("active_streams_after", 1, "STREAM_LEAK"),
            ("drained_ns", WINDOW_SLOTS[2][0] * NS + 1, "DRAIN_TIME"),
            ("opened_ns", True, "SEGMENT_OPEN"),
            ("orders_enabled", True, "SOURCE_HEALTH"),
        )
        for field, value, reason in mutations:
            fixture = receipts()
            fixture[1][field] = value
            with (
                self.subTest(field=field),
                self.assertRaisesRegex(PolicyRejected, reason),
            ):
                verify_segments(fixture)
        fixture = receipts()
        fixture[1]["products"]["BTC-USD"]["sse_bytes"] = MAX_STREAM_BYTES + 1
        with self.assertRaisesRegex(PolicyRejected, "BYTE_CAP"):
            verify_segments(fixture)

    def test_reject_earlier_window_replay_even_with_internal_parity(self):
        fixture = receipts()
        fixture[3]["products"] = copy.deepcopy(fixture[0]["products"])
        with self.assertRaisesRegex(PolicyRejected, "RECONNECT_REGRESSION"):
            verify_segments(fixture)
