import hashlib
import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from p0f4_actions_adapter import (
    PROOF_NAME,
    ReviewedEntry,
    create_git_lock,
    make_review_receipt,
    reviewed_zip,
    runner_plan,
)
from p0f4_dispatch_contract import LOCK_PREFIX, approval_path
from p0f4_offline_policy import PolicyRejected
from p0f4_one_shot import DEVELOPMENT_REF, REPOSITORY
from test_p0f4_dispatch_contract import DOC, EVENT, PROOF


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo).decode().strip()


def commit(repo):
    git(repo, "add", ".")
    git(
        repo,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-qm",
        "test",
    )
    return git(repo, "rev-parse", "HEAD")


class ActionsAdapterTests(unittest.TestCase):
    def test_proof_artifact_exact_zip_source_and_no_arming(self):
        head = "a" * 40
        doc = make_review_receipt(head=head, proof=PROOF, run_id=55, run_attempt=1)
        for overrides in ({}, {"launch_authorized": True}, {"attempts_started": True}):
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w") as z:
                z.writestr(PROOF_NAME, json.dumps(doc | overrides))
            raw = stream.getvalue()
            args = {
                "sha256": hashlib.sha256(raw).hexdigest(),
                "head": head,
                "run_id": 55,
            }
            if overrides:
                with self.assertRaisesRegex(PolicyRejected, "ACTIONS_PROOF_SCHEMA"):
                    reviewed_zip(raw, **args)
            else:
                self.assertEqual(
                    reviewed_zip(raw, **args), ReviewedEntry(head, PROOF, 55)
                )

    def test_runner_uses_actual_git_parent_and_exact_descriptor_blob(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            (repo / "original").write_text("kept")
            old = repo / ".github/release-evidence/p0f4-30m-approval.json"
            old.parent.mkdir(parents=True)
            old.write_text("retained historical approval")
            baseline = commit(repo)
            arm = repo / approval_path(DOC["scope_id"])
            arm.write_text(json.dumps(DOC | {"runtime_head": baseline}))
            event_head = commit(repo)
            event_data = root / "event.json"
            event_data.write_text(
                json.dumps(EVENT | {"before": baseline, "after": event_head})
            )
            env = {
                "GITHUB_REPOSITORY": REPOSITORY,
                "GITHUB_REF": DEVELOPMENT_REF,
                "GITHUB_EVENT_NAME": "push",
                "GITHUB_SHA": event_head,
                "GITHUB_RUN_ID": "700",
                "GITHUB_RUN_ATTEMPT": "1",
            }
            review = ReviewedEntry(baseline, PROOF, 70)
            record = runner_plan(repo, event_data, env, review, now_s=100)
            self.assertEqual(record.reservation.envelope.head_sha, baseline)
            self.assertEqual(record.run_id, 700)
            (repo / "original").write_text("tamper")
            # The tracked descriptor is read from the checked event commit, not disk.
            arm.write_text("wrong working draft")
            runner_plan(repo, event_data, env, review, now_s=100)
            wrong = commit(repo)
            with self.assertRaisesRegex(PolicyRejected, "ACTIONS_EVENT_EDITS"):
                runner_plan(
                    repo, event_data, env | {"GITHUB_SHA": wrong}, review, now_s=100
                )

    def test_remote_adapter_fixed_request_and_no_retry(self):
        ref, sha = LOCK_PREFIX + "a" * 64, "e" * 40
        opener = MagicMock()
        response = opener.open.return_value.__enter__.return_value
        response.status = 201
        response.read.return_value = json.dumps(
            {
                "ref": ref,
                "object": {"sha": sha, "type": "commit"},
            }
        ).encode()
        with patch("p0f4_actions_adapter.build_opener", return_value=opener):
            self.assertEqual(
                create_git_lock("fake-test-token", ref=ref, sha=sha)["sha"], sha
            )
            req = opener.open.call_args.args[0]
            self.assertEqual(req.method, "POST")
            self.assertEqual(
                req.full_url, f"https://api.github.com/repos/{REPOSITORY}/git/refs"
            )
            self.assertEqual(json.loads(req.data), {"ref": ref, "sha": sha})
            opener.open.reset_mock()
            opener.open.side_effect = URLError("ambiguous")
            with self.assertRaisesRegex(PolicyRejected, "ACTIONS_LOCK_NOT_CONFIRMED"):
                create_git_lock("fake-test-token", ref=ref, sha=sha)
            opener.open.assert_called_once()
