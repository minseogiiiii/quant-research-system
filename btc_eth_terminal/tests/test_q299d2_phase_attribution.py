"""Negative controls for phase attribution (no network)."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from q299d2_instrument import collector, replace_once
from q299d2_instrument import fixture as instrument_fixture
from q299d2_phase_attribution import PHASES, audit_phase


def fixture():
    rows = []
    records = {}
    for i in range(3):
        stamps = {key: str(1_000_000_000 + i * 120_000_000 + j)
                  for j, key in enumerate(PHASES)}
        rows.append({"sequence": i + 10, **stamps})
        records[i + 10] = (int(stamps["receive"]), 5_200_000)
    return {"first_sequence": 10, "phase_trace": rows}, records


class PhaseContract(unittest.TestCase):
    def test_insufficient_input_is_not_upgraded(self):
        offered, records = fixture()
        result = audit_phase(offered, records)
        self.assertEqual(result["receive_large_bytes_100ms"], 5_200_000)
        self.assertFalse(result["large_only_target_met"])
        self.assertFalse(result["qualification_evidence"])

    def test_missing_trace_rejected(self):
        offered, records = fixture()
        offered["phase_trace"].pop()
        with self.assertRaisesRegex(ValueError, "TRACE_INCOMPLETE"):
            audit_phase(offered, records)

    def test_wrong_receive_rejected(self):
        offered, records = fixture()
        records[10] = (0, 5_200_000)
        with self.assertRaisesRegex(ValueError, "ARCHIVE_RECEIVE_MISMATCH"):
            audit_phase(offered, records)

    def test_reordered_sequences_rejected(self):
        offered, records = fixture()
        offered["phase_trace"].reverse()
        with self.assertRaisesRegex(ValueError, "SEQUENCE_JOIN"):
            audit_phase(offered, records)

    def test_reversed_phase_rejected(self):
        offered, records = fixture()
        offered["phase_trace"][0]["write_end"] = "0"
        with self.assertRaisesRegex(ValueError, "TRACE_ORDER"):
            audit_phase(offered, records)

    def test_exact_tracked_sources_instrument_and_parse(self):
        root = Path(__file__).resolve().parents[1]
        sources = (
            (collector, root / "scripts/btc_eth_multiday_v20.mjs"),
            (instrument_fixture, root / "tests/q299d_recurrent_mock.mjs"),
        )
        with tempfile.TemporaryDirectory() as directory:
            for patch, source in sources:
                with self.subTest(source=source.name):
                    # Always verify the original tracked bytes, including when
                    # the runtime checkout contains an instrumented collector.
                    original = subprocess.check_output(
                        ["git", "show",
                         f"HEAD:btc_eth_terminal/{source.relative_to(root)}"],
                        cwd=root, text=True,
                    )
                    instrumented = patch(original)
                    self.assertNotEqual(original, instrumented)
                    target = Path(directory) / source.name
                    target.write_text(instrumented)
                    subprocess.run(["node", "--check", str(target)], check=True)

    def test_missing_and_duplicate_anchors_rejected(self):
        for value in ("missing", "twice twice"):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "ANCHOR_MISMATCH"),
            ):
                replace_once(value, "twice", "new")


if __name__ == "__main__":
    unittest.main()
