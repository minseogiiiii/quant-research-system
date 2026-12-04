import json
import unittest
from unittest.mock import patch

from p0f4_actions_adapter import ReviewedEntry
from p0f4_actions_live_once import (
    OFFLINE_PATH,
    OFFLINE_WORKFLOW,
    fetch_reviewed_proof,
    main,
)
from p0f4_offline_policy import PolicyRejected
from p0f4_one_shot import REPOSITORY

HEAD = "a" * 40
DIGEST = "b" * 64
RUN = {
    "id": 50,
    "path": OFFLINE_PATH,
    "workflow_id": OFFLINE_WORKFLOW,
    "head_sha": HEAD,
    "head_branch": "development/p0f4-offline-policy-20261204",
    "repository": {"full_name": REPOSITORY},
    "event": "push",
    "status": "completed",
    "conclusion": "success",
    "run_attempt": 1,
}
ARTIFACT = {"id": 60, "digest": "sha256:" + DIGEST}


class LiveOnceTests(unittest.TestCase):
    def test_review_import_requires_successful_first_attempt_and_exact_artifact(self):
        history = json.dumps({"workflow_runs": [RUN]}).encode()
        listing = json.dumps({"artifacts": [ARTIFACT]}).encode()
        expected = ReviewedEntry(HEAD, "c" * 64, 50)
        with (
            patch("p0f4_actions_live_once.request", side_effect=[history, listing]),
            patch("p0f4_actions_live_once.fetch_bytes", return_value=b"fake") as fetch,
            patch(
                "p0f4_actions_live_once.reviewed_zip", return_value=expected
            ) as verify,
        ):
            self.assertEqual(fetch_reviewed_proof("test-token", HEAD), expected)
            fetch.assert_called_once_with(
                REPOSITORY,
                "test-token",
                artifact_id=60,
                name="p0f4-entry-dry-proof",
                run_id=50,
                sha=HEAD,
                zip_sha=DIGEST,
            )
            verify.assert_called_once_with(b"fake", sha256=DIGEST, head=HEAD, run_id=50)

    def test_wrong_review_workflow_or_rerun_never_reaches_artifact(self):
        for delta in (
            {"workflow_id": 1},
            {"conclusion": "failure"},
            {"run_attempt": 2},
        ):
            first = json.dumps({"workflow_runs": [RUN | delta]}).encode()
            with (
                patch("p0f4_actions_live_once.request", return_value=first) as request,
                patch("p0f4_actions_live_once.fetch_bytes") as fetch,
                self.assertRaises(PolicyRejected),
            ):
                fetch_reviewed_proof("test-token", HEAD)
            request.assert_called_once()
            fetch.assert_not_called()

    def test_local_invocation_fails_before_any_external_work(self):
        with (
            patch.dict("os.environ", {}, clear=True),
            patch("p0f4_actions_live_once.fetch_reviewed_proof") as fetch,
            self.assertRaisesRegex(PolicyRejected, "DISPATCH_NOT_ACTIONS"),
        ):
            main()
        fetch.assert_not_called()
