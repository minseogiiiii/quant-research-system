"""Check a one-shot arming event against reviewed evidence. Never dispatch on import."""

from __future__ import annotations

import re
from dataclasses import dataclass

from independent_soak_replay import strict_json
from p0f4_offline_policy import DURATION, PRODUCTS, exact_int, need
from p0f4_one_shot import (
    DEVELOPMENT_REF,
    HEX40,
    HEX64,
    REPOSITORY,
    Envelope,
    Reservation,
    verify_reservation,
)

ARM_PATH_PREFIX = ".github/release-evidence/p0f4-30m-approval-"
ARM_PATH_PATTERN = re.compile(re.escape(ARM_PATH_PREFIX) + r"[a-f0-9]{64}\.json")
LOCK_PREFIX = "refs/heads/qualification/p0f4-consumed/"
REVIEWED_SCHEMA = "p0f4_single_public_read_only_v1"
FIELDS = {
    "schema",
    "scope_id",
    "runtime_head",
    "runtime_receipt_sha",
    "not_before_s",
    "before_s",
    "duration_s",
    "products",
    "max_reconnects",
    "orders_enabled",
}


@dataclass(frozen=True)
class ReviewedEntry:
    """Independently authenticated source and proof from successful offline CI."""

    runtime_head: str
    runtime_receipt_sha: str
    ci_run_id: int


@dataclass(frozen=True)
class DispatchPlan:
    reservation: Reservation
    event_head: str
    lock_ref: str
    run_id: int


def approval_path(scope_id):
    need(isinstance(scope_id, str) and HEX64.fullmatch(scope_id), "DISPATCH_SCOPE_ID")
    return ARM_PATH_PREFIX + scope_id + ".json"


def plan_dispatch(
    raw_approval,
    *,
    reviewed,
    event,
    path_changes,
    parents_of_arm,
    run_id,
    run_attempt,
    now_s,
):
    """Validate event facts supplied by trusted CI, not a public webhook body alone."""
    need(type(reviewed) is ReviewedEntry, "DISPATCH_UNREVIEWED")
    exact_int(reviewed.ci_run_id, 1, 2**63 - 1, "DISPATCH_CI_RUN")
    need(
        type(raw_approval) is bytes and 0 < len(raw_approval) <= 4096,
        "DISPATCH_SCOPE_SIZE",
    )
    doc = strict_json(raw_approval)
    need(type(doc) is dict and set(doc) == FIELDS, "DISPATCH_SCOPE_SCHEMA")
    need(
        doc["schema"] == REVIEWED_SCHEMA
        and doc["runtime_head"] == reviewed.runtime_head
        and doc["runtime_receipt_sha"] == reviewed.runtime_receipt_sha
        and type(doc["duration_s"]) is int
        and doc["duration_s"] == DURATION
        and type(doc["products"]) is list
        and doc["products"] == sorted(PRODUCTS)
        and type(doc["max_reconnects"]) is int
        and doc["max_reconnects"] == 0
        and doc["orders_enabled"] is False,
        "DISPATCH_SCOPE",
    )
    need(
        isinstance(event, dict)
        and event.get("ref") == DEVELOPMENT_REF
        and isinstance(event.get("repository"), dict)
        and event["repository"].get("full_name") == REPOSITORY
        and all(event.get(k) is False for k in ("created", "deleted", "forced"))
        and event.get("before") == reviewed.runtime_head
        and isinstance(event.get("after"), str)
        and HEX40.fullmatch(event["after"])
        and event["after"] != event["before"]
        and tuple(parents_of_arm) == (reviewed.runtime_head,)
        and tuple(path_changes) == (("A", approval_path(doc["scope_id"])),),
        "DISPATCH_EVENT",
    )
    envelope = Envelope(
        REPOSITORY, DEVELOPMENT_REF, reviewed.runtime_head, run_id, run_attempt
    )
    approval = Reservation(
        doc["scope_id"],
        envelope,
        reviewed.runtime_receipt_sha,
        doc["not_before_s"],
        doc["before_s"],
    )
    verify_reservation(approval, envelope, reviewed.runtime_receipt_sha, now_s)
    plan = DispatchPlan(
        approval, event["after"], LOCK_PREFIX + approval.scope_id, run_id
    )
    return plan


def claim_dispatch_ref(plan, create_unique_ref):
    """Create-once remote lock before launch. Caller must never retry a failed call."""
    need(
        type(plan) is DispatchPlan
        and isinstance(plan.event_head, str)
        and HEX40.fullmatch(plan.event_head)
        and isinstance(plan.reservation.scope_id, str)
        and HEX64.fullmatch(plan.reservation.scope_id)
        and plan.lock_ref == LOCK_PREFIX + plan.reservation.scope_id,
        "DISPATCH_LOCK_SCOPE",
    )
    # The adapter must perform a ref CREATE, not a ref update or force-push.
    result = create_unique_ref(ref=plan.lock_ref, sha=plan.event_head)
    need(
        isinstance(result, dict)
        and type(result.get("status")) is int
        and result["status"] == 201
        and result.get("ref") == plan.lock_ref
        and result.get("sha") == plan.event_head,
        "DISPATCH_LOCK_NOT_CREATED",
    )
    return {"scope_claimed": True, "launch_authorized": False}
