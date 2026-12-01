"""D4 controls for trace joins, CPU counters and exact fixture syntax."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from q299d2_phase_attribution import PHASES
from q299d4_cpu_attribution import CPU_PHASES, RESOURCE_KEYS, audit_cpu
from q299d4_instrument import fixture


def evidence():
    offered = {"first_sequence": 10, "phase_trace": [], "cpu_trace": []}
    records = {}
    for i in range(3):
        stamps = {p: str(1_000_000_000 + i * 120_000_000 + j * 1000)
                  for j, p in enumerate(PHASES)}
        seq = 10 + i
        offered["phase_trace"].append({"sequence": seq, **stamps})
        offered["cpu_trace"].append({
            "sequence": seq,
            "thread_us": {p: 100 * i + j for j, p in enumerate(CPU_PHASES)},
            "process_us": 10,
            "resource_delta": dict.fromkeys(RESOURCE_KEYS, 0),
        })
        records[seq] = (int(stamps["receive"]), 5_200_000)
    return offered, records


class CPUContract(unittest.TestCase):
    def test_failed_load_cannot_be_upgraded(self):
        offered, records = evidence()
        result = audit_cpu(offered, records)
        self.assertFalse(result["large_only_target_met"])
        self.assertFalse(result["cpu_diagnostic"]["qualification_evidence"])
        rows = result["cpu_diagnostic"]["frames"]
        self.assertEqual(rows[1]["adjacent_receive_gap_ns"], 120_000_000)
        self.assertEqual(rows[0]["thread_cpu_us"], 7)

    def test_missing_cpu_trace(self):
        offered, records = evidence()
        offered["cpu_trace"].pop()
        with self.assertRaisesRegex(ValueError, "TRACE_INCOMPLETE"):
            audit_cpu(offered, records)

    def test_mismatched_sequence(self):
        offered, records = evidence()
        offered["cpu_trace"][1]["sequence"] = 10
        with self.assertRaisesRegex(ValueError, "SEQUENCE_JOIN"):
            audit_cpu(offered, records)

    def test_negative_counter(self):
        offered, records = evidence()
        offered["cpu_trace"][0]["process_us"] = -1
        with self.assertRaisesRegex(ValueError, "BAD_COUNTER"):
            audit_cpu(offered, records)

    def test_counter_regression(self):
        offered, records = evidence()
        offered["cpu_trace"][0]["thread_us"]["parsed"] = 99
        with self.assertRaisesRegex(ValueError, "CPU_COUNTER_REGRESSION"):
            audit_cpu(offered, records)

    def test_exact_fixture_syntax(self):
        root = Path(__file__).resolve().parents[1]
        source = root / "tests/q299d_recurrent_mock.mjs"
        patched = fixture(source.read_text())
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "fixture.mjs"
            target.write_text(patched)
            subprocess.run(["node", "--check", str(target)], check=True)


if __name__ == "__main__":
    unittest.main()
