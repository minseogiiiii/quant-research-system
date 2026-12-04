"""GitHub runner facts and create-once reference adapter. No live dispatcher."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import zipfile
from pathlib import Path
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from independent_soak_replay import strict_json
from p0f4_dispatch_contract import (
    ARM_PATH_PATTERN,
    LOCK_PREFIX,
    ReviewedEntry,
    plan_dispatch,
)
from p0f4_offline_policy import PolicyRejected, exact_int, need
from p0f4_one_shot import DEVELOPMENT_REF, HEX40, HEX64, REPOSITORY

PROOF_NAME = "p0f4-entry-dry-proof.json"
PROOF_SCHEMA = "p0f4_entry_dry_proof_v1"
LOCK_URL = f"https://api.github.com/repos/{REPOSITORY}/git/refs"
MAX_RECEIPT = 8192


def make_review_receipt(*, head, proof, run_id, run_attempt):
    need(
        isinstance(head, str)
        and HEX40.fullmatch(head)
        and isinstance(proof, str)
        and HEX64.fullmatch(proof),
        "ACTIONS_PROOF_IDENTITIES",
    )
    exact_int(run_id, 1, 2**63 - 1, "ACTIONS_PROOF_RUN")
    exact_int(run_attempt, 1, 1, "ACTIONS_PROOF_ATTEMPT")
    return {
        "schema": PROOF_SCHEMA,
        "runtime_head": head,
        "runtime_receipt_sha": proof,
        "ci_run_id": run_id,
        "ci_run_attempt": run_attempt,
        "attempts_started": 0,
        "launch_authorized": False,
        "orders_enabled": False,
    }


def reviewed_zip(raw, *, sha256, head, run_id):
    need(
        0 < len(raw) <= MAX_RECEIPT and hashlib.sha256(raw).hexdigest() == sha256,
        "ACTIONS_PROOF_ZIP_PIN",
    )
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        need(archive.namelist() == [PROOF_NAME], "ACTIONS_PROOF_INVENTORY")
        need(0 < archive.getinfo(PROOF_NAME).file_size <= 4096, "ACTIONS_PROOF_SIZE")
        need(archive.testzip() is None, "ACTIONS_PROOF_CRC")
        data = strict_json(archive.read(PROOF_NAME))
    need(type(data) is dict, "ACTIONS_PROOF_SCHEMA")
    expect = make_review_receipt(
        head=head,
        proof=data["runtime_receipt_sha"],
        run_id=run_id,
        run_attempt=1,
    )
    need(
        data == expect
        and data["launch_authorized"] is False
        and data["orders_enabled"] is False
        and type(data["attempts_started"]) is int
        and type(data["ci_run_attempt"]) is int
        and type(data["ci_run_id"]) is int,
        "ACTIONS_PROOF_SCHEMA",
    )
    return ReviewedEntry(head, data["runtime_receipt_sha"], run_id)


def runner_plan(checkout, event_file, env, reviewed, *, now_s):
    """Validate Git push ancestry and its lone tracked addition without arming."""
    repo, event_file = Path(checkout), Path(event_file)
    need(
        env.get("GITHUB_REPOSITORY") == REPOSITORY
        and env.get("GITHUB_REF") == DEVELOPMENT_REF
        and env.get("GITHUB_EVENT_NAME") == "push",
        "ACTIONS_RUNNER_CONTEXT",
    )

    def git(*args):
        return subprocess.check_output(
            ["git", *args],
            cwd=repo,
            timeout=10,
            env={"PATH": os.environ["PATH"], "GIT_OPTIONAL_LOCKS": "0"},
        )

    head = git("rev-parse", "--verify", "HEAD").decode("ascii").strip()
    need(head == env.get("GITHUB_SHA"), "ACTIONS_EVENT_HEAD")
    parents = git("show", "-s", "--format=%P", head).decode("ascii").split()
    need(len(parents) == 1, "ACTIONS_EVENT_PARENTS")
    edits = git("diff", "--name-status", "--no-renames", "-z", parents[0], head)
    fields = edits.split(b"\0")
    need(
        len(fields) == 3 and fields[0] == b"A" and fields[2] == b"",
        "ACTIONS_EVENT_EDITS",
    )
    added_path = fields[1].decode("ascii")
    need(ARM_PATH_PATTERN.fullmatch(added_path), "ACTIONS_APPROVAL_PATH")
    object_ref = f"{head}:{added_path}"
    exact_int(int(git("cat-file", "-s", object_ref)), 1, 4096, "ACTIONS_SCOPE_BLOB")
    raw = git("show", object_ref)
    with event_file.open("rb") as stream:
        event_bytes = stream.read(256 * 1024 + 1)
    need(len(event_bytes) <= 256 * 1024, "ACTIONS_EVENT_SIZE")
    event = strict_json(event_bytes)
    need(isinstance(event, dict) and event.get("after") == head, "ACTIONS_EVENT_HEAD")
    return plan_dispatch(
        raw,
        reviewed=reviewed,
        event=event,
        path_changes=(("A", added_path),),
        parents_of_arm=parents,
        run_id=int(env["GITHUB_RUN_ID"]),
        run_attempt=int(env["GITHUB_RUN_ATTEMPT"]),
        now_s=now_s,
    )


class RejectRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def create_git_lock(token, *, ref, sha):
    """Only POST the fixed scope ref. Never follow redirects or repeat calls."""
    need(
        isinstance(token, str)
        and token
        and not any(c.isspace() for c in token)
        and isinstance(ref, str)
        and ref.startswith(LOCK_PREFIX)
        and HEX64.fullmatch(ref.removeprefix(LOCK_PREFIX))
        and isinstance(sha, str)
        and HEX40.fullmatch(sha),
        "ACTIONS_LOCK_SCOPE",
    )
    request = Request(
        LOCK_URL,
        method="POST",
        data=json.dumps({"ref": ref, "sha": sha}, separators=(",", ":")).encode(),
        headers={
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with build_opener(RejectRedirect()).open(request, timeout=8) as reply:
            need(reply.status == 201, "ACTIONS_LOCK_NOT_NEW")
            raw = reply.read(MAX_RECEIPT + 1)
    except (URLError, TimeoutError, OSError) as exc:
        # Scope state may be ambiguous. Refuse, and never retry from this adapter.
        raise PolicyRejected("P0F4_ACTIONS_LOCK_NOT_CONFIRMED") from exc
    need(len(raw) <= MAX_RECEIPT, "ACTIONS_LOCK_RESPONSE_BOUND")
    data = strict_json(raw)
    need(
        type(data) is dict
        and data.get("ref") == ref
        and isinstance(data.get("object"), dict)
        and data["object"].get("sha") == sha
        and data["object"].get("type") == "commit",
        "ACTIONS_LOCK_RESPONSE_SCOPE",
    )
    return {"status": 201, "ref": ref, "sha": sha}
