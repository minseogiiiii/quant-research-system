"""Local negative controls; independent CLI audit uses the actual reviewed ZIP."""

import hashlib
import io
import json
import unittest
import zipfile
from datetime import datetime
from unittest.mock import patch

import p0d32_offline_policy as policy
import p0d32_reviewed_evidence as proof


def _logs():
    markers = []
    for marker, observed in proof.WITNESSES.items():
        prefix = (
            "# "
            if marker == "D32_BYTE_STRESS"
            else "test_case (test_p0d32_fixture.Suite.test_case) ... "
        )
        markers.append(prefix + marker + " " + json.dumps(observed))
    return "\n".join(
        markers
        + [
            "Ran 25 tests in 3.933s",
            "OK",
            "# tests 17",
            "# pass 17",
            "# fail 0",
            "# cancelled 0",
            "# skipped 0",
            "# todo 0",
        ]
    )


def _zip(logs, extra=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("ruff.txt", "All checks passed!\n")
        archive.writestr("tests.txt", logs)
        if extra:
            archive.writestr(extra, "rejected")
    return buffer.getvalue()


class ReviewedEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.raw = _zip(_logs())
        self.now = datetime.fromisoformat("2026-12-06T08:00:00Z")
        self.run = {
            "id": proof.RUN,
            "head_sha": proof.HEAD,
            "head_branch": proof.BRANCH,
            "workflow_id": proof.WORKFLOW,
            "run_attempt": 1,
            "event": "push",
            "repository": {"id": proof.REPO_ID},
            "status": "completed",
            "conclusion": "success",
        }
        self.job = {
            "id": proof.JOB,
            "run_id": proof.RUN,
            "head_sha": proof.HEAD,
            "run_attempt": 1,
            "name": "preflight-only",
            "status": "completed",
            "conclusion": "success",
        }
        self.artifact = {
            "id": proof.ARTIFACT,
            "name": "d32-preflight-evidence",
            "expired": False,
            "expires_at": proof.EXPIRY,
            "workflow_run": {
                "id": proof.RUN,
                "repository_id": proof.REPO_ID,
                "head_repository_id": proof.REPO_ID,
                "head_sha": proof.HEAD,
                "head_branch": proof.BRANCH,
            },
        }

    def _verify(self, raw=None, *, repin=False):
        raw = self.raw if raw is None else raw
        pinned = raw if repin else self.raw
        digest = hashlib.sha256(pinned).hexdigest()
        receipt = {
            "size_in_bytes": len(pinned),
            "digest": f"sha256:{digest}",
            **self.artifact,
        }
        # Unit controls exercise the policy after a matching test-only pin. The
        # CLI never accepts a ZIP pin from supplied metadata.
        with patch.multiple(proof, ZIP_SIZE=len(pinned), DIGEST=digest):
            return proof.verify_offline_evidence(
                self.run, self.job, receipt, raw, now=self.now
            )

    def test_positive_output_cannot_authorize(self):
        result = self._verify()
        self.assertIs(result["offline_artifact_verified"], True)
        self.assertIs(result["market_capture_authorized"], False)
        self.assertIs(result["execution_ready"], False)

    def test_reviewed_caps_match_offline_policy(self):
        self.assertEqual(
            self._verify()["caps"],
            {
                "parent_seconds": policy.HARD_NS // policy.NS,
                "fence_seconds": policy.FENCE_NS // policy.NS,
                "exclusive_setup_seconds": policy.SETUP_NS // policy.NS,
                "target_ready_seconds": policy.READY_NS // policy.NS,
                "raw_and_encoded_bytes_each": policy.BUDGET,
                "records": policy.MESSAGES,
                "encoded_frame_bytes": policy.FRAME,
                "producer_rss_bytes": policy.RSS,
                "initial_free_bytes": policy.PREFLIGHT,
                "reserve_free_bytes": policy.RESERVE,
            },
        )

    def test_exact_run_job_and_artifact_only(self):
        for record, field, replacement in (
            (self.run, "run_attempt", 2),
            (self.run, "run_attempt", True),
            (self.run, "head_sha", "1" * 40),
            (self.run, "event", "workflow_dispatch"),
            (self.job, "id", proof.JOB + 1),
            (self.job, "run_attempt", 2),
            (self.job, "conclusion", "skipped"),
            (self.artifact, "expired", 0),
            (self.artifact, "id", proof.ARTIFACT + 1),
            (self.artifact["workflow_run"], "head_repository_id", 1),
        ):
            with (
                self.subTest(field=field),
                patch.dict(record, {field: replacement}),
                self.assertRaises(proof.EvidenceRejected),
            ):
                self._verify()

    def test_expiry_is_exclusive(self):
        self.now = datetime.fromisoformat(proof.EXPIRY)
        with self.assertRaises(proof.EvidenceRejected):
            self._verify()

    def test_changed_bytes_and_wrong_member(self):
        with self.assertRaisesRegex(proof.EvidenceRejected, "digest"):
            self._verify(self.raw[:-1] + bytes([self.raw[-1] ^ 1]))
        with self.assertRaisesRegex(proof.EvidenceRejected, "inventory"):
            self._verify(_zip(_logs(), "../tests.txt"), repin=True)

    def test_rehashed_false_claims_rejected(self):
        logs = _logs()
        for old, new in (
            ('"armed": false', '"armed": 0'),
            ('"capture_messages": 0', '"capture_messages": false'),
            ('"ready_clock_started": false', '"ready_clock_started": true'),
            ('"sealed_messages": 56', '"sealed_messages": 56, "sealed_messages": 56'),
            ('"sealed_messages": 56', '"sealed_messages": NaN'),
            ('"sealed_messages": 56', '"sealed_messages": 56.0'),
            ('"archived_bytes": 500000000', '"archived_bytes": 499999999'),
            ('"synthetic": true', '"synthetic": false'),
            ("# skipped 0", "# skipped 1"),
            ("Ran 25", "Ran 24"),
        ):
            with (
                self.subTest(old=old, new=new),
                self.assertRaises(proof.EvidenceRejected),
            ):
                self._verify(_zip(logs.replace(old, new, 1)), repin=True)

    def test_duplicate_witness_rejected(self):
        logs = _logs()
        with self.assertRaisesRegex(proof.EvidenceRejected, "duplicate"):
            self._verify(_zip(logs + "\n" + logs.splitlines()[0]), repin=True)
