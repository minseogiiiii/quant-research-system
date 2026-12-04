"""Fixed scope environment and monitor for a pre-started dedicated receiver session."""

from __future__ import annotations

import os
import time
from pathlib import Path

from p0f4_capacity import capacity
from p0f4_clock_bridge import FixtureClock
from p0f4_offline_policy import DURATION, NS, exact_int, need
from p0f4_process_guard import ProcessGuard
from q293_long_policy import DISK_RESERVE


def receiver_env(work, tap, pipe_fd, *, path):
    work, tap = Path(work), Path(tap)
    need(work.is_absolute() and work.resolve(strict=True) == work, "SUPERVISOR_WORK")
    need(tap == work / "tap.sock" and len(os.fsencode(tap)) <= 100, "SUPERVISOR_TAP")
    exact_int(pipe_fd, 3, 999_999, "SUPERVISOR_FD")
    cap = capacity(DURATION)
    need(
        cap["total_raw_frame_bytes"] == cap["total_encoded_line_bytes"] == 500_000_000,
        "SUPERVISOR_CAPS",
    )
    # Fresh allowlist, not a copy of the invoking process's environment.
    return {
        "PATH": path,
        "P0E_QUARANTINE_CANDIDATE": "1",
        "P0F4_QUALIFICATION_MODE": "supervised-1800-v1",
        "P0F4_SCOPE_PIPE_FD": str(pipe_fd),
        "SOAK_TEST_FIXTURE": "0",
        "SOAK_DURATION_SECONDS": str(DURATION),
        "SOAK_RAW_BUDGET_BYTES": str(cap["total_raw_frame_bytes"]),
        "SOAK_ARCHIVE_BUDGET_BYTES": str(cap["total_encoded_line_bytes"]),
        "SOAK_DISK_RESERVE_BYTES": str(DISK_RESERVE),
        "SOAK_CHUNK_LIMIT_BYTES": "8000000",
        "V36_LIVE_TAP_SOCKET": str(tap),
    }


def supervise_started_receiver(child, *, work, started_ns, observer, log):
    """Attach guard to the owned session. An exit status alone can never pass."""
    clock = FixtureClock(Path(work), started_ns)
    try:
        guard = ProcessGuard(
            child,
            work,
            started_ns=started_ns,
            deadline_ns=started_ns + (DURATION + 75) * NS,
        )
    except Exception:
        ProcessGuard.reap_owned(child)
        raise
    try:
        observer.start(child.pid)
        while child.poll() is None:
            clock.poll()
            guard.tick()
            observer.checkpoint()
            need(os.fstat(log.fileno()).st_size <= 128 * 1024, "SUPERVISOR_LOG_BOUND")
            time.sleep(0.25)
        observed_end = time.monotonic_ns()
        need(observed_end <= guard.deadline, "SUPERVISOR_DEADLINE")
        need(child.returncode == 2, "SUPERVISOR_EXIT")
        need(
            guard.samples and observed_end - guard.samples[-1][0] <= NS,
            "SUPERVISOR_GAP",
        )
        need(os.fstat(log.fileno()).st_size <= 128 * 1024, "SUPERVISOR_LOG_BOUND")
        observer.finish()
        clock.poll()
        bridge = clock.seal(observed_end)
        producer = observer.verify_producer_clock(bridge, DURATION)
    finally:
        guard.close()
    return {
        "process": guard.summary(),
        "clock": bridge,
        "producer_clock": producer,
        "operational_capture_verified": False,
        "orders_enabled": False,
    }
