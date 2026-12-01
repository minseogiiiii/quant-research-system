"""Exact storage probe syntax and strict operation attribution controls."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from q299d5_instrument import collector, fixture
from q299d5_storage_attribution import LABELS, audit_storage
from test_q299d4_cpu_attribution import evidence


def storage_evidence():
    offered, records = evidence()
    offered["storage_trace"] = [
        {"sequence": row["sequence"], "operations": [{
            "label": "statfs", "start": row["envelope"],
            "end": row["write_start"], "cpu_us": 0,
        }]} for row in offered["phase_trace"]
    ]
    return offered, records


class StorageContract(unittest.TestCase):
    def test_failed_load_remains_failed(self):
        offered, records = storage_evidence()
        result = audit_storage(offered, records)
        self.assertFalse(result["large_only_target_met"])
        self.assertFalse(result["storage_diagnostic"]["qualification_evidence"])

    def test_missing_operation_rejected(self):
        offered, records = storage_evidence()
        offered["storage_trace"][0]["operations"] = []
        with self.assertRaisesRegex(ValueError, "OPERATION_COUNT"):
            audit_storage(offered, records)

    def test_wrong_sequence_rejected(self):
        offered, records = storage_evidence()
        offered["storage_trace"][0]["sequence"] = 999
        with self.assertRaisesRegex(ValueError, "SEQUENCE_JOIN"):
            audit_storage(offered, records)

    def test_outside_interval_rejected(self):
        offered, records = storage_evidence()
        offered["storage_trace"][0]["operations"][0]["start"] = "0"
        with self.assertRaisesRegex(ValueError, "OPERATION_ORDER_OR_BOUNDS"):
            audit_storage(offered, records)

    def test_incomplete_rotation_rejected(self):
        offered, records = storage_evidence()
        row = offered["storage_trace"][0]["operations"][0]
        row["label"] = "chunk_fsync"
        with self.assertRaisesRegex(ValueError, "STORAGE_CONTRACT"):
            audit_storage(offered, records)

    def test_rotation_order_and_accounting(self):
        offered, records = storage_evidence()
        for trace, phase in zip(offered["storage_trace"],
                                offered["phase_trace"], strict=True):
            start = int(phase["envelope"])
            trace["operations"] = [
                {"label": label, "start": str(start + i * 10),
                 "end": str(start + (i + 1) * 10), "cpu_us": 0}
                for i, label in enumerate(LABELS)
            ]
        result = audit_storage(offered, records)["storage_diagnostic"]
        self.assertTrue(all(row["rotation"] for row in result["frames"]))
        self.assertTrue(all(row["unattributed_wall_ns"] == 820
                            for row in result["frames"]))

    def test_exact_tracked_source_syntax(self):
        root = Path(__file__).resolve().parents[1]
        paths = (
            (collector, "scripts/btc_eth_multiday_v20.mjs"),
            (fixture, "tests/q299d_recurrent_mock.mjs"),
        )
        with tempfile.TemporaryDirectory() as directory:
            for patch, relative in paths:
                original = subprocess.check_output(
                    ["git", "show", f"HEAD:btc_eth_terminal/{relative}"],
                    cwd=root, text=True,
                )
                target = Path(directory) / Path(relative).name
                target.write_text(patch(original))
                subprocess.run(["node", "--check", str(target)], check=True)


if __name__ == "__main__":
    unittest.main()
