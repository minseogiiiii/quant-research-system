import json
import os
import tempfile
import unittest
from pathlib import Path

from p0f4_fixture_receipt import encode_receipt
from p0f4_segmented_fixture import run_segmented_fixture


class JointFixtureTests(unittest.TestCase):
    def test_seven_windows_on_same_guarded_synthetic_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run_segmented_fixture(Path(tmp).resolve() / "work")
        self.assertEqual(r["segments"]["windows"], 7)
        self.assertTrue(r["segments"]["fixture_wall_clock_verified"])
        self.assertTrue(r["segments"]["fixture_native_rotation_verified"])
        self.assertEqual(r["segments"]["fixture_lease_gate"]["peers"], 14)
        self.assertFalse(r["segments"]["fixture_lease_gate"]["capture_authorized"])
        self.assertGreaterEqual(r["segments"]["matched_receipts"]["BTC-USD"], 14)
        self.assertGreaterEqual(r["segments"]["matched_receipts"]["ETH-USD"], 14)
        self.assertTrue(r["archive"]["tap_archive_byte_parity"])
        self.assertFalse(r["segments"]["live_30m_approved"])
        self.assertFalse(r["source"]["research_admitted"])
        print(
            "P0F4_JOINT_FIXTURE",
            json.dumps(
                {
                    "windows": r["segments"]["windows"],
                    "matched_receipts": r["segments"]["matched_receipts"],
                    "receiver_ready_span_ns": r["source"]["coverage"][
                        "receiver_ready_span_ns"
                    ],
                    "sealed_messages": r["archive"]["tap"]["messages"],
                    "sealed_line_bytes": r["archive"]["tap"]["bytes"],
                    "synthetic": True,
                },
                sort_keys=True,
            ),
            flush=True,
        )
        target = os.environ.get("P0F4_RECEIPT")
        if target:
            payload = encode_receipt(
                r,
                source_sha=os.environ["GITHUB_SHA"],
                run_id=int(os.environ["GITHUB_RUN_ID"]),
                run_attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]),
            )
            with Path(target).open("xb") as f:
                f.write(payload)
