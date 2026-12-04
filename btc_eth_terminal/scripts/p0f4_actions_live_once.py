"""Trusted Actions dispatcher for the explicitly armed development push only."""

from __future__ import annotations

import json
import os
import subprocess
import time
from functools import partial
from pathlib import Path
from urllib.parse import urlencode

from p0f4_30m_preflight import (
    F3_ARTIFACT,
    F3_COMMIT,
    F3_RUN,
    F3_ZIP,
    F4_ARTIFACT,
    F4_COMMIT,
    F4_RUN,
    F4_ZIP,
)
from p0f4_actions_adapter import create_git_lock, reviewed_zip, runner_plan
from p0f4_dispatch_contract import claim_dispatch_ref
from p0f4_failure_diagnostics import EntryFailure, exception_codes
from p0f4_offline_policy import exact_int, need
from p0f4_one_shot import HEX40, HEX64, REPOSITORY
from p0f4_supervised_entry import (
    GATEWAY_ARTIFACT,
    GATEWAY_RUN,
    GATEWAY_SOURCE,
    GATEWAY_ZIP_SHA,
    build_entry_evidence,
    run_once,
)
from q29_artifact_transport import METADATA_LIMIT, fetch_bytes, request

OFFLINE_WORKFLOW = 440676523
OFFLINE_PATH = ".github/workflows/p0f4_offline_policy.yml"
DRY_NAME = "p0f4-entry-dry-proof"
API = f"https://api.github.com/repos/{REPOSITORY}"


def fetch_reviewed_proof(token, head):
    """Independently verify offline CI succeeded on this exact parent and attempt."""
    need(isinstance(head, str) and HEX40.fullmatch(head), "DISPATCH_REVIEW_HEAD")
    query = urlencode(
        {"event": "push", "head_sha": head, "status": "success", "per_page": 10}
    )
    history = json.loads(
        request(
            f"{API}/actions/workflows/{OFFLINE_WORKFLOW}/runs?{query}",
            token,
            limit=METADATA_LIMIT,
        )
    )
    runs = history["workflow_runs"]
    need(type(runs) is list and len(runs) == 1, "DISPATCH_REVIEW_RUN_COUNT")
    (run,) = runs
    need(
        run["head_sha"] == head
        and run["head_branch"] == "development/p0f4-offline-policy-20261204"
        and run["path"] == OFFLINE_PATH
        and run["workflow_id"] == OFFLINE_WORKFLOW
        and run["repository"]["full_name"] == REPOSITORY
        and run["event"] == "push"
        and run["status"] == "completed"
        and run["conclusion"] == "success",
        "DISPATCH_REVIEW_RUN",
    )
    exact_int(run["run_attempt"], 1, 1, "DISPATCH_REVIEW_ATTEMPT")
    run_id = exact_int(run["id"], 1, 2**63 - 1, "DISPATCH_REVIEW_RUN_ID")
    listing = json.loads(
        request(
            f"{API}/actions/runs/{run_id}/artifacts?" + urlencode({"name": DRY_NAME}),
            token,
            limit=METADATA_LIMIT,
        )
    )
    artifacts = listing["artifacts"]
    need(
        type(artifacts) is list and len(artifacts) == 1,
        "DISPATCH_REVIEW_ARTIFACT_COUNT",
    )
    (artifact,) = artifacts
    digest = artifact["digest"]
    need(
        isinstance(digest, str)
        and digest.startswith("sha256:")
        and HEX64.fullmatch(digest.removeprefix("sha256:")),
        "DISPATCH_REVIEW_DIGEST",
    )
    sha = digest.removeprefix("sha256:")
    raw = fetch_bytes(
        REPOSITORY,
        token,
        artifact_id=artifact["id"],
        name=DRY_NAME,
        run_id=run_id,
        sha=head,
        zip_sha=sha,
    )
    return reviewed_zip(raw, sha256=sha, head=head, run_id=run_id)


def main():
    need(
        os.environ.get("GITHUB_ACTIONS") == "true"
        and os.environ.get("RUNNER_OS") == "Linux",
        "DISPATCH_NOT_ACTIONS",
    )
    checkout = Path.cwd().resolve()
    runtime = checkout / ".p0f4-runtime"
    reference = checkout / ".p0f4-reference" / "btc_eth_terminal"
    temp = Path(os.environ["RUNNER_TEMP"]).resolve()
    output = temp / "p0f4-live-result"
    output.mkdir(mode=0o700)
    target = temp / "p0f4-30m-capture"
    ledger = temp / "p0f4-live-ledger"
    ledger.mkdir(mode=0o700)
    token = os.environ["GH_TOKEN"]

    def fetch(artifact, name, run, source, sha):
        return fetch_bytes(
            REPOSITORY,
            token,
            artifact_id=artifact,
            name=name,
            run_id=run,
            sha=source,
            zip_sha=sha,
        )

    stage = "reviewed_entry"
    try:
        # Trusted checked-out object, not a user-supplied SHA or proof digest.
        parent = (
            subprocess.check_output(
                ["git", "rev-parse", "--verify", "HEAD^"],
                cwd=checkout,
                timeout=10,
            )
            .decode("ascii")
            .strip()
        )
        reviewed = fetch_reviewed_proof(token, parent)
        plan = runner_plan(
            checkout,
            os.environ["GITHUB_EVENT_PATH"],
            os.environ,
            reviewed,
            now_s=int(time.time()),
        )
        stage = "prerequisite_artifacts"
        data = {
            "f3_zip": fetch(
                F3_ARTIFACT, "p0f3-public-http-sse-aggregate", F3_RUN, F3_COMMIT, F3_ZIP
            ),
            "f4_zip": fetch(
                F4_ARTIFACT, "p0f4-offline-fixture-aggregate", F4_RUN, F4_COMMIT, F4_ZIP
            ),
            "gateway_zip": fetch(
                GATEWAY_ARTIFACT,
                "p0f4-offline-fixture-aggregate",
                GATEWAY_RUN,
                GATEWAY_SOURCE,
                GATEWAY_ZIP_SHA,
            ),
        }
        stage = "host_and_runtime"
        actual = build_entry_evidence(runtime, target, reference, head=parent, **data)
        need(actual == reviewed.runtime_receipt_sha, "DISPATCH_RECOMPUTED_PROOF")
        stage = "one_use_scope_lock"
        claim_dispatch_ref(plan, partial(create_git_lock, token))
        stage = "capture_and_verification"
        # The child receives only the dedicated non-secret receiver allowlist.
        receipt = run_once(
            runtime,
            target,
            reference,
            ledger=ledger,
            approved=plan.reservation,
            observed=plan.reservation.envelope,
            **data,
        )
        receipt |= {"run_id": plan.run_id, "source_sha": parent, "run_attempt": 1}
        status = 0
    except Exception as exc:
        # Do not write exception details, temporary paths or raw source to artifacts.
        receipt = {
            "status": "ATTEMPT_NOT_VERIFIED",
            "failure_class": type(exc).__name__,
            "stage": stage,
            "reason_codes": exception_codes(exc),
            "orders_enabled": False,
            "research_admitted": False,
            "five_hour_approved": False,
        }
        if isinstance(exc, EntryFailure):
            receipt["receiver_diagnostic"] = exc.diagnostic
        status = 2
    with (output / "receipt.json").open("x", encoding="utf-8") as out:
        json.dump(receipt, out, sort_keys=True, separators=(",", ":"))
    print(receipt["status"], flush=True)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
