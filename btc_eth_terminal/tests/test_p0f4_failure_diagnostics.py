import json
import tempfile
import unittest
from pathlib import Path

from p0f4_failure_diagnostics import EntryFailure, exception_codes, producer_summary
from p0f4_offline_policy import PolicyRejected


class FailureDiagnosticsTests(unittest.TestCase):
    def test_known_chain_is_preserved_without_paths_tokens_or_messages(self):
        inner = PolicyRejected("P0F2_STATE_AGE /private/work token=secret")
        outer = PolicyRejected("P0F4_SUPERVISOR_EXIT data=private")
        outer.__cause__ = inner
        inner.__cause__ = outer
        self.assertEqual(
            exception_codes(outer), ["P0F2_STATE_AGE", "P0F4_SUPERVISOR_EXIT"]
        )

    def test_sealed_manifest_exports_only_allowlisted_codes(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp).resolve()
            root = work / "soak_evidence" / "test"
            root.mkdir(parents=True)
            (root / "manifest.json").write_text(
                json.dumps(
                    {
                        "finished": True,
                        "finish_reason": "P0F4_FIRST_SOURCE_FAULT",
                        "faults": [
                            {"reason": "SOURCE: Error: SEQUENCE_GAP secret or quote"},
                            {"reason": "another code SECRET_TOKEN"},
                        ],
                        "source_payload": "must not leave",
                    }
                )
            )
            result = EntryFailure(
                "receiver_monitor", ValueError("private path"), work
            ).diagnostic
            self.assertEqual(
                result,
                {
                    "phase": "receiver_monitor",
                    "codes": [],
                    "producer": {
                        "manifest_present": True,
                        "finished": True,
                        "finish_codes": ["P0F4_FIRST_SOURCE_FAULT"],
                        "producer_fault_codes": ["SEQUENCE_GAP"],
                    },
                },
            )

    def test_missing_bad_and_symlinked_evidence_never_read_as_valid(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp).resolve()
            self.assertEqual(producer_summary(work), {"manifest_present": False})
            root = work / "soak_evidence" / "test"
            root.mkdir(parents=True)
            f = root / "manifest.json"
            f.write_text("broken json")
            self.assertEqual(producer_summary(work), {"manifest_present": False})
            f.unlink()
            another = work / "unrelated"
            another.write_text('{"finished":true}')
            f.symlink_to(another)
            self.assertEqual(producer_summary(work), {"manifest_present": False})
