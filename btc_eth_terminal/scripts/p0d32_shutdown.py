"""Bounded close witness for an already-owned Linux session; never starts one."""

from __future__ import annotations

import os
import signal
import time

from p0f4_process_guard import ProcessGuard, proc_session

NS = 1_000_000_000
POLL_NS = 10_000_000
MAX_CLEANUP_NS = 30 * NS


class ShutdownUnverified(RuntimeError):
    """The caller must not assert that the child was reaped within bounds."""


def close_owned_session(child, *, escalate_ns, hard_ns):
    """After the intake fence, TERM, escalate, and prove bounded session cleanup.

    The caller must own the running Popen via start_new_session=True. This
    component has no spawn path, and verifies only that dedicated Linux session.
    """
    started = time.monotonic_ns()
    if (
        type(escalate_ns) is not int
        or type(hard_ns) is not int
        or not started < escalate_ns < hard_ns <= started + MAX_CLEANUP_NS
    ):
        raise ShutdownUnverified("D32_SHUTDOWN_DEADLINE")
    pid = child.pid
    try:
        owned = (
            child.poll() is None
            and os.getsid(pid) == pid
            and os.getpgid(pid) == pid
            and pid != os.getsid(0)
        )
    except ProcessLookupError:
        owned = False
    if not owned:
        raise ShutdownUnverified("D32_SHUTDOWN_OWNERSHIP")

    ProcessGuard._signal_session(pid, signal.SIGTERM)
    killed = False
    while True:
        leader_reaped = child.poll() is not None
        empty = not proc_session(pid)
        now = time.monotonic_ns()
        if now >= hard_ns:
            # Safety cleanup can still run, but must never count as on-time.
            if not empty:
                ProcessGuard._signal_session(pid, signal.SIGKILL)
            raise ShutdownUnverified("D32_SHUTDOWN_UNVERIFIED")
        if leader_reaped and empty:
            return {
                "shutdown": "KILL_REAPED" if killed else "TERM_REAPED",
                "elapsed_ns": now - started,
                "session_empty": True,
                "exit_status": child.returncode,
            }
        if not killed and now >= escalate_ns:
            ProcessGuard._signal_session(pid, signal.SIGKILL)
            killed = True
            continue
        deadline = hard_ns if killed else escalate_ns
        time.sleep(min(POLL_NS, deadline - now) / NS)
