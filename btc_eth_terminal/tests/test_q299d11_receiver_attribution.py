"""Controls for D11 trace binding and instrumentation."""
import unittest

from q299d11_receiver_attribution import CPU_PHASES, PHASES, attribute


def example():
    traces = []
    records = {}
    for i in range(3):
        wall = {p: str(10000 * i + 100 * j)
                for j, p in enumerate(PHASES)}
        cpu = {p: i * 10 + j for j, p in enumerate(CPU_PHASES)}
        traces.append({"sequence": i, "wall": wall, "cpu": cpu})
        records[i] = (int(wall["receive"]), 5200000)
    return {"first_sequence": 0, "d11_trace": traces}, records


class ReceiverDiagnostic(unittest.TestCase):
    def test_exact_archive_binding(self):
        offered, records = example()
        result = attribute(offered, records)
        self.assertFalse(result["qualification_evidence"])
        self.assertEqual(result["frames"][1]["adjacent_receive_gap_ns"], 10000)

    def test_reject_missing_trace(self):
        offered, records = example()
        offered["d11_trace"].pop()
        with self.assertRaisesRegex(ValueError, "D11_TRACE_CONTRACT"):
            attribute(offered, records)

    def test_reject_wrong_receive_time(self):
        offered, records = example()
        records[0] = (999, 5200000)
        with self.assertRaisesRegex(ValueError, "D11_TRACE_CONTRACT"):
            attribute(offered, records)

    def test_reject_clock_regression(self):
        offered, records = example()
        offered["d11_trace"][1]["cpu"]["submitted"] = 0
        with self.assertRaisesRegex(ValueError, "D11_TRACE_CONTRACT"):
            attribute(offered, records)
