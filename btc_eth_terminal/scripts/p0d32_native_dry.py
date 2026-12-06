"""D32 exact native preconnect witness. There is intentionally no live mode."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path
from types import MappingProxyType

from independent_soak_replay import strict_json
from p0d32_offline_policy import (
    BUDGET,
    FENCE_NS,
    FRAME,
    HARD_NS,
    MESSAGES,
    READY_NS,
    RESERVE,
    RSS,
    SETUP_NS,
    startup_fence,
)
from p0f4_failure_diagnostics import DIAG_MAX_MANIFEST, read_diagnostic_file
from p0f4_process_guard import ProcessGuard, proc_session

SCRIPT = Path(__file__).resolve().with_name("p0d32_native_no_socket.mjs")
EXPECTED = MappingProxyType({
    "mode": "preconnect-only", "setup_ns": SETUP_NS,
    "ready_target_ns": READY_NS, "intake_fence_ns": FENCE_NS,
    "hard_deadline_ns": HARD_NS, "byte_cap": BUDGET, "frame_cap": FRAME,
    "message_cap": MESSAGES, "rss_cap": RSS, "reconnects": 0, "orders": False,
})


class DryRejected(ValueError):
    """The no-socket precheck was refused or its evidence was not verified."""


def require_dry_scope(value):
    if type(value) is not dict or set(value) != set(EXPECTED):
        raise DryRejected("D32_PRECONNECT_ONLY")
    if any(type(value[k]) is not type(v) or value[k] != v for k, v in EXPECTED.items()):
        raise DryRejected("D32_PRECONNECT_ONLY")


def pinned_empty_archive(work):
    root = work / "archive"
    raw = read_diagnostic_file(root / "manifest.json", DIAG_MAX_MANIFEST)
    m = strict_json(raw)
    expected = {
        "required_duration_seconds": 1800, "p0f4_supervised_duration": 1800,
        "synthetic_fixture": False, "ready_for_research": False,
        "production_candidate_never_admit": True, "orders_enabled": False,
        "finished": True, "finish_reason": "SIGTERM_QUARANTINE", "messages": 0,
        "bytes": 0, "total_reconnects": 0, "chunks": [], "faults": [],
    }
    if any(type(m.get(k)) is not type(v) or m[k] != v for k, v in expected.items()):
        raise DryRejected("D32_DRY_MANIFEST")
    if "capture_window_start_ready_utc" in m or "p0d10_diagnostic_only" in m:
        raise DryRejected("D32_DRY_MANIFEST")
    if (
        {x.name for x in work.iterdir()} != {"archive"}
        or {x.name for x in root.iterdir()} != {"manifest.json", "chunks"}
        or (root / "chunks").is_symlink()
        or any((root / "chunks").iterdir())
    ):
        raise DryRejected("D32_DRY_INVENTORY")
    policy = m["rolling_policy"]
    if (
        policy["raw_budget_bytes"] != BUDGET
        or policy["archived_jsonl_budget_bytes"] != BUDGET
        or policy["chunk_target_bytes"] != 8_000_000
        or m["resource_telemetry"]["disk_reserve_bytes"] != RESERVE
    ):
        raise DryRejected("D32_DRY_MANIFEST")
    (conn,) = m["connections"]
    if (
        type(conn["id"]) is not int or conn["id"] != 0
        or type(conn["messages"]) is not int or conn["messages"] != 0
        or conn["last_sequence"] is not None or conn["state"] != "DISCONNECTED"
    ):
        raise DryRejected("D32_DRY_MANIFEST")
    return hashlib.sha256(raw).hexdigest()


def run_native_dry(scope, scratch):
    require_dry_scope(scope)  # This must remain before creating a directory or child.
    scratch = Path(scratch)
    if scratch.resolve(strict=True) != scratch:
        raise DryRejected("D32_PRIVATE_SCRATCH")
    st = scratch.stat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise DryRejected("D32_PRIVATE_SCRATCH")
    free = shutil.disk_usage(scratch).free
    if startup_fence(free):
        raise DryRejected("D32_PREFLIGHT_DISK")
    node = shutil.which("node")
    if node is None:
        raise DryRejected("D32_NATIVE_NODE_MISSING")
    started = time.monotonic_ns()
    with tempfile.TemporaryDirectory(prefix="d32-native-", dir=scratch) as folder:
        work = Path(folder)
        child = subprocess.Popen(
            [node, str(SCRIPT), "--preconnect-only", str(work)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env={"PATH": os.defpath, "P0D32_NO_SOCKET": "1"},
        )
        try:
            if child.wait(timeout=8) != 0 or proc_session(child.pid):
                raise DryRejected("D32_DRY_PROCESS")
            manifest_sha = pinned_empty_archive(work)
        finally:
            if child.poll() is None or proc_session(child.pid):
                ProcessGuard.reap_owned(child)
    return {
        "mode": "preconnect-only",
        "market_observation_verified": False, "qualification_verified": False,
        "ready_clock_started": False, "armed": False, "orders_enabled": False,
        "first_scope_consumed": False, "capture_messages": 0,
        "manifest_sha256": manifest_sha, "session_empty_after_wait": True,
        "elapsed_ns": time.monotonic_ns() - started,
    }
