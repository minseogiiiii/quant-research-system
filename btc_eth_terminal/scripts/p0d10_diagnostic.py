"""One authorized ten-minute maximum diagnostic, not qualification."""

import json
import os
import re
import resource
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from independent_soak_replay import strict_json
from p0f4_actions_adapter import create_git_lock
from p0f4_dispatch_contract import LOCK_PREFIX
from p0f4_failure_diagnostics import (
    DIAG_MAX_MANIFEST,
    allowed_codes,
    producer_summary,
    read_diagnostic_file,
)

REPO = "minseogiiiii/quant-research-system"
BRANCH = "development/p0d10-duplicate-diagnostic-20261206"
ARM = re.compile(r"\.github/release-evidence/p0d10-diagnostic-([a-f0-9]{64})\.json")
SHA = re.compile(r"[a-f0-9]{40}")
HERE = Path(__file__).resolve().parent
LIMIT = 120_000_000
WALL_S = 590


def require(ok, code):
    if not ok:
        raise ValueError(code)


def check_arm(event, env, commit, parent, changes, arm, now):
    require(
        env.get("GITHUB_ACTIONS") == "true"
        and env.get("GITHUB_EVENT_NAME") == "push"
        and env.get("GITHUB_REPOSITORY") == REPO
        and env.get("GITHUB_REF") == f"refs/heads/{BRANCH}"
        and env.get("GITHUB_RUN_ATTEMPT") == "1"
        and SHA.fullmatch(commit) and SHA.fullmatch(parent)
        and env.get("GITHUB_SHA") == event.get("after") == commit
        and event.get("before") == parent
        and event.get("forced") is False,
        "D10_EVENT_SCOPE",
    )
    require(len(changes) == 1 and changes[0][0] == "A", "D10_EXACT_DIFF")
    match = ARM.fullmatch(changes[0][1])
    require(match is not None, "D10_DESCRIPTOR_PATH")
    require(
        type(arm) is dict and set(arm) == {"scope", "parent", "expires_utc_s"}
        and arm["scope"] == match[1] and arm["parent"] == parent
        and type(arm["expires_utc_s"]) is int
        and now < arm["expires_utc_s"] <= now + 900,
        "D10_DESCRIPTOR_BOUND",
    )
    return LOCK_PREFIX + match[1]


def authorize():
    env = os.environ
    def git(*args):
        return subprocess.check_output(
            ["git", *args], env={"PATH": env["PATH"]}, timeout=8
        )
    commit = git("rev-parse", "HEAD").decode().strip()
    top = git("rev-list", "--parents", "-n", "1", "HEAD").decode().split()
    require(len(top) == 2 and top[0] == commit, "D10_SINGLE_PARENT")
    parent = top[1]
    fields = git("diff", "--name-status", "-z", parent, commit, "--").split(b"\0")
    require(len(fields) == 3 and fields[2] == b"", "D10_EXACT_DIFF")
    changes = [(fields[0].decode("ascii"), fields[1].decode("ascii"))]
    require(ARM.fullmatch(changes[0][1]), "D10_DESCRIPTOR_PATH")
    arm_ref = f"{commit}:{changes[0][1]}"
    require(int(git("cat-file", "-s", arm_ref)) <= 512, "D10_DESCRIPTOR_SIZE")
    with Path(env["GITHUB_EVENT_PATH"]).open("rb") as stream:
        event_bytes = stream.read(128 * 1024 + 1)
    require(len(event_bytes) <= 128 * 1024, "D10_EVENT_SIZE")
    lock = check_arm(
        strict_json(event_bytes), env, commit, parent, changes,
        strict_json(git("show", arm_ref)), int(time.time()),
    )
    require(shutil.disk_usage(env["RUNNER_TEMP"]).free >= 5 * 1024**3, "D10_DISK")
    create_git_lock(env["GH_TOKEN"], ref=lock, sha=commit)
    return commit


def bounded_count(obj, key, maximum):
    v = obj.get(key)
    return v if type(v) is int and 0 <= v <= maximum else None


def receipt(work):
    detail = producer_summary(work)
    report = {
        "schema": "p0d10_observation_v1",
        "producer": detail,
        "orders_enabled": False,
        "qualification_verified": False,
        "root_cause_proven": False,
        "reconnect_limit": 0,
        "max_wall_seconds": WALL_S,
    }
    if not detail.get("manifest_present"):
        return report
    (path,) = work.glob("soak_evidence/*/manifest.json")
    meta = strict_json(read_diagnostic_file(path, DIAG_MAX_MANIFEST))
    if meta.get("finished") is not True:
        return report | {"finished": False}
    require(len(meta["connections"]) == 1 and meta["total_reconnects"] == 0,
            "D10_EPOCH_COUNT")
    conn = meta["connections"][0]
    report |= {
        "finished": meta["finished"] is True,
        "observed_messages": bounded_count(meta, "messages", 200_000),
        "open_callbacks": bounded_count(conn, "diagnostic_open_callbacks", 2),
        "subscription_sends": bounded_count(conn, "diagnostic_subscribe_sends", 3),
        "subscription_acknowledgements": bounded_count(
            conn, "diagnostic_subscribe_acks", 200_000
        ),
        "accepted_snapshot_envelopes": bounded_count(
            conn, "diagnostic_snapshot_envelopes", 2
        ),
        "heartbeat_count": bounded_count(conn, "heartbeat_count", 200_000),
        "raw_published": False,
    }
    return report


def run_producer(work, *, fixture=None, preconnect=False):
    require(type(preconnect) is bool and not (preconnect and fixture), "D10_TEST_MODE")
    env = {
        "PATH": os.environ["PATH"],
        "P0E_QUARANTINE_CANDIDATE": "1",
        "P0D10_DIAGNOSTIC": "public-v1",
        "SOAK_TEST_FIXTURE": "0",
        "SOAK_DURATION_SECONDS": "560",
        "SOAK_RAW_BUDGET_BYTES": str(LIMIT),
        "SOAK_ARCHIVE_BUDGET_BYTES": str(LIMIT),
        "GITHUB_ACTIONS": os.environ.get("GITHUB_ACTIONS", ""),
    }
    if preconnect:
        env |= {"GITHUB_ACTIONS": "true", "P0D10_DRY_RUN": "1"}
    args = ["node"]
    if fixture is not None:
        env |= {
            "SOAK_TEST_FIXTURE": "1",
            "P0D10_DIAGNOSTIC": "fixture-v1",
            "SOAK_DURATION_SECONDS": "15",
            "V36_TAP_FIXTURE_MODE": "1",
            "Q292_SYNTHETIC_FAULT": "" if fixture == "clean" else fixture,
        }
        args += ["--import", str(HERE.parent / "tests/q292_dual_source_mock.mjs")]
        (work / "inject_fault").touch()
    args += [str(HERE / "p0e_quarantine_collector.mjs")]
    started = time.monotonic()
    timed_out = False
    with (work / "producer.log").open("xb") as log:
        try:
            process = subprocess.run(
                args, env=env, cwd=work, stdout=log, stderr=log,
                timeout=25 if fixture is not None or preconnect else WALL_S,
                check=False,
            )
            result = process.returncode
        except subprocess.TimeoutExpired:
            timed_out, result = True, None
    safe_startup_codes = []
    if result == 1 and not timed_out:
        with (work / "producer.log").open("rb") as output:
            log = output.read(2048).decode("utf-8", errors="replace")
        safe_startup_codes = allowed_codes(" ".join(
            line.strip()[:90] for line in log.splitlines() if line.startswith("Error:")
        ))
    return receipt(work) | {
        "synthetic_only": fixture is not None,
        "preconnect_only": preconnect,
        "safe_startup_codes": safe_startup_codes,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "process_timed_out": timed_out,
        "producer_exit_status": result,
        "peak_child_rss_kib": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
    }


def main():
    try:
        commit = authorize()
    except Exception:
        print("D10_SCOPE_NOT_STARTED", flush=True)
        return 2
    result = Path(os.environ["RUNNER_TEMP"]) / "p0d10-result.json"
    with tempfile.TemporaryDirectory(prefix="p0d10-", dir=result.parent) as tmp:
        try:
            report = run_producer(Path(tmp))
        except Exception:
            report = {"schema": "p0d10_observation_v1", "diagnostic_unverified": True}
        report |= {
            "run_id": int(os.environ["GITHUB_RUN_ID"]),
            "commit": commit,
            "scope_consumed": True,
            "qualification_verified": False,
            "root_cause_proven": False,
            "orders_enabled": False,
            "raw_published": False,
        }
        with result.open("x") as stream:
            json.dump(report, stream, sort_keys=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
