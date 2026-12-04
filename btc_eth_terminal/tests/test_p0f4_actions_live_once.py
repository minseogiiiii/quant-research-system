import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import URLError

from p0f4_actions_adapter import ReviewedEntry
from p0f4_actions_live_once import (
    OFFLINE_PATH,
    OFFLINE_WORKFLOW,
    fetch_reviewed_proof,
    main,
)
from p0f4_failure_diagnostics import EntryFailure
from p0f4_offline_policy import NS, PolicyRejected
from p0f4_one_shot import REPOSITORY
from p0f4_process_guard import proc_session
from p0f4_supervised_gateway import SupervisedGateway
from p0f4_supervisor import supervise_started_receiver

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

    def test_gateway_fault_reaps_receiver_and_survives_dispatcher_receipt(self):
        for peer_failure, expected_code in (
            (None, "P0F4_SEGMENT_PREMATURE_EOF"),
            (b"", "P0F3_SSE_TRUNCATED"),
            (ValueError("P0F4_SEGMENT_PREMATURE_EOF private"), "P0F4_SEGMENT_CLIENT"),
            (TimeoutError("private socket path"), "P0F4_SEGMENT_PEER_SOCKET_TIMEOUT"),
            (URLError(TimeoutError("private URL")), "P0F4_SEGMENT_PEER_SOCKET_TIMEOUT"),
        ):
            with self.subTest(code=expected_code, fault=type(peer_failure).__name__):
                self.assert_gateway_failure_receipt(peer_failure, expected_code)

    def assert_gateway_failure_receipt(self, peer_failure, expected_code):
        with tempfile.TemporaryDirectory() as temp:
            gateway = SupervisedGateway()
            gateway.base = "http://127.0.0.1:9"
            now = time.monotonic_ns()
            gateway.schedule = SimpleNamespace(
                slot=lambda _: (now, now + NS, now + 2 * NS),
                check_health=Mock(),
                session="synthetic-test",
            )
            gateway.engine = SimpleNamespace(_cv=threading.Lock(), health=Mock())
            gateway.ready.set()
            reviewed = ReviewedEntry(HEAD, DIGEST, 50)
            env = {
                "GITHUB_ACTIONS": "true",
                "RUNNER_OS": "Linux",
                "RUNNER_TEMP": temp,
                "GITHUB_EVENT_PATH": "unused.json",
                "GH_TOKEN": "private-test-token",
            }

            observed_codes = []

            def local_receiver(_, work, *args, **kwargs):
                work.mkdir()
                with (work / "private.log").open("wb") as log:
                    started = time.monotonic_ns()
                    child = subprocess.Popen(
                        [sys.executable, "-c", "import time; time.sleep(30)"],
                        cwd=work,
                        stdout=log,
                        stderr=log,
                        start_new_session=True,
                    )
                    observer = Mock()
                    observer.start.side_effect = lambda _: gateway.coordinate()
                    observer.checkpoint.side_effect = gateway.checkpoint
                    try:
                        supervise_started_receiver(
                            child,
                            work=work,
                            started_ns=started,
                            observer=observer,
                            log=log,
                        )
                        self.fail("gateway failure was accepted")
                    except PolicyRejected as exc:
                        observed_codes.append(str(exc))
                        raise EntryFailure("receiver_monitor", exc, work) from exc
                    finally:
                        self.assertIsNotNone(child.poll())
                        self.assertFalse(proc_session(child.pid))
                        observer.finish.assert_not_called()

            with (
                patch.dict("os.environ", env, clear=True),
                patch(
                    "p0f4_actions_live_once.subprocess.check_output",
                    return_value=HEAD.encode(),
                ),
                patch(
                    "p0f4_actions_live_once.fetch_reviewed_proof", return_value=reviewed
                ),
                patch("p0f4_actions_live_once.runner_plan"),
                patch("p0f4_actions_live_once.fetch_bytes", return_value=b""),
                patch(
                    "p0f4_actions_live_once.build_entry_evidence", return_value=DIGEST
                ),
                patch("p0f4_actions_live_once.claim_dispatch_ref") as claim,
                patch(
                    "p0f4_actions_live_once.run_once", side_effect=local_receiver
                ) as run,
                patch("p0f4_segmented_fixture.build_opener") as opener,
            ):
                if peer_failure is None:
                    # Peer returns before sending its opening handshake.
                    gateway.peer = Mock(return_value=None)
                elif peer_failure == b"":
                    response = Mock()
                    opener.return_value.open.return_value = nullcontext(response)
                    response.status = 200
                    response.headers.get_content_type.return_value = "text/event-stream"
                    response.readline.return_value = b""
                else:
                    opener.return_value.open.side_effect = peer_failure
                self.assertEqual(main(), 2)
                claim.assert_called_once()
                run.assert_called_once()
            self.assertEqual(observed_codes, [expected_code])
            raw = (Path(temp) / "p0f4-live-result/receipt.json").read_text()
            receipt = json.loads(raw)
            self.assertEqual(receipt["status"], "ATTEMPT_NOT_VERIFIED")
            self.assertEqual(receipt["stage"], "capture_and_verification")
            self.assertEqual(receipt["reason_codes"], [expected_code])
            self.assertEqual(receipt["receiver_diagnostic"]["codes"], [expected_code])
            self.assertFalse(receipt["orders_enabled"])
            self.assertFalse(receipt["five_hour_approved"])
            self.assertFalse(gateway.complete.is_set())
            self.assertEqual(gateway.windows, [])
            self.assertNotIn("private", raw)
