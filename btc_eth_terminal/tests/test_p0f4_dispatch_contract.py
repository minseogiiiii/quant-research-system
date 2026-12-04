import json
import unittest
from unittest.mock import Mock

from p0f4_dispatch_contract import (
    REVIEWED_SCHEMA,
    ReviewedEntry,
    approval_path,
    claim_dispatch_ref,
    plan_dispatch,
)
from p0f4_offline_policy import PolicyRejected
from p0f4_one_shot import DEVELOPMENT_REF, REPOSITORY

HEAD = "a" * 40
ARMED = "c" * 40
PROOF = "d" * 64
# Independent trusted CI value, not obtained from the arming descriptor.
REVIEWED = ReviewedEntry(HEAD, PROOF, 4488)
DOC = {
    "schema": REVIEWED_SCHEMA,
    "scope_id": "e" * 64,
    "runtime_head": HEAD,
    "runtime_receipt_sha": PROOF,
    "not_before_s": 100,
    "before_s": 150,
    "duration_s": 1800,
    "products": ["BTC-USD", "ETH-USD"],
    "max_reconnects": 0,
    "orders_enabled": False,
}
EVENT = {
    "ref": DEVELOPMENT_REF,
    "repository": {"full_name": REPOSITORY},
    "created": False,
    "deleted": False,
    "forced": False,
    "before": HEAD,
    "after": ARMED,
}

ARM_PATH = approval_path(DOC["scope_id"])


def plan(doc=None, **overrides):
    args = {
        "reviewed": REVIEWED,
        "event": EVENT,
        "path_changes": [("A", ARM_PATH)],
        "parents_of_arm": (HEAD,),
        "run_id": 5000,
        "run_attempt": 1,
        "now_s": 100,
    } | overrides
    return plan_dispatch(json.dumps(DOC if doc is None else doc).encode(), **args)


class DispatchTests(unittest.TestCase):
    def test_push_must_only_add_approved_scope_to_exact_witness_parent(self):
        outcome = plan()
        self.assertEqual(outcome.event_head, ARMED)
        self.assertEqual(outcome.reservation.envelope.head_sha, HEAD)
        self.assertEqual(outcome.reservation.envelope.run_id, 5000)
        self.assertEqual(outcome.reservation.duration_s, 1800)

    def test_cannot_arm_from_wrong_head_or_replay_or_piggyback_code(self):
        for changes, code in (
            ({"event": EVENT | {"before": "f" * 40}}, "DISPATCH_EVENT"),
            ({"event": EVENT | {"forced": True}}, "DISPATCH_EVENT"),
            ({"event": EVENT | {"ref": "refs/heads/main"}}, "DISPATCH_EVENT"),
            (
                {
                    "path_changes": [
                        ("A", ARM_PATH),
                        ("M", ".github/workflows/other.yml"),
                    ]
                },
                "DISPATCH_EVENT",
            ),
            ({"path_changes": [("M", ARM_PATH)]}, "DISPATCH_EVENT"),
            ({"path_changes": [("A", approval_path("f" * 64))]}, "DISPATCH_EVENT"),
            ({"parents_of_arm": (HEAD, "f" * 40)}, "DISPATCH_EVENT"),
            ({"run_attempt": 2}, "ATTEMPT_RUN_ATTEMPT"),
            ({"now_s": 150}, "ATTEMPT_EXPIRED_OR_EARLY"),
            ({"reviewed": None}, "DISPATCH_UNREVIEWED"),
        ):
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(PolicyRejected, code),
            ):
                plan(**changes)

    def test_scope_cannot_replace_independent_proof_or_expand_permissions(self):
        for delta in (
            {"runtime_receipt_sha": "f" * 64},
            {"duration_s": 18000},
            {"max_reconnects": 1},
            {"orders_enabled": True},
            {"products": ["BTC-USD"]},
        ):
            with (
                self.subTest(delta=delta),
                self.assertRaisesRegex(PolicyRejected, "DISPATCH_SCOPE"),
            ):
                plan(DOC | delta)

    def test_remote_create_must_be_exact_new_claim_and_never_retry(self):
        scope = plan()
        body = {"status": 201, "ref": scope.lock_ref, "sha": ARMED}
        adapter = Mock(return_value=body)
        self.assertEqual(
            claim_dispatch_ref(scope, adapter),
            {"scope_claimed": True, "launch_authorized": False},
        )
        adapter.assert_called_once_with(ref=scope.lock_ref, sha=ARMED)
        for result in (body | {"status": 422}, body | {"sha": HEAD}, None):
            with self.subTest(result=result):
                rejected = Mock(return_value=result)
                with self.assertRaisesRegex(
                    PolicyRejected, "DISPATCH_LOCK_NOT_CREATED"
                ):
                    claim_dispatch_ref(scope, rejected)
                rejected.assert_called_once()
