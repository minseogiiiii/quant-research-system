"""F4 Linux process witness. Never starts a collector or grants approval."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

from p0f4_offline_policy import NS, need
from q293_long_policy import DISK_RESERVE, GIB, process_sample


def proc_session(session_id):
    """List session members including zombies and separate process groups."""
    members = {}
    for path in Path("/proc").iterdir():
        if not path.name.isdecimal():
            continue
        try:
            fields = (path / "stat").read_text().rsplit(")", 1)[1].split()
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            # Cannot attest cleanup when the process table is not inspectable.
            need(False, "PROC_VISIBILITY")
        if int(fields[3]) == session_id:
            members[int(path.name)] = (fields[0], int(fields[2]), int(fields[19]))
    return members


class ProcessGuard:
    """Monitor an existing dedicated-session Popen; retain no payloads."""

    def __init__(self, child, work, *, started_ns, deadline_ns):
        now = time.monotonic_ns()
        need(
            0 <= started_ns <= now < deadline_ns <= started_ns + 1875 * NS,
            "MONITOR_DEADLINE",
        )
        need(child.poll() is None, "CHILD_ALREADY_EXITED")
        need(
            os.getsid(child.pid) == child.pid and os.getpgid(child.pid) == child.pid,
            "CHILD_SESSION",
        )
        self.child = child
        self.work = work
        self.started = started_ns
        self.deadline = deadline_ns
        self.samples = []
        self.identities = set()
        self.reaped = False

    def tick(self):
        now = time.monotonic_ns()
        need(now <= self.deadline, "PROCESS_DEADLINE")
        last = self.samples[-1][0] if self.samples else self.started
        need(
            last <= now <= last + NS and (not self.samples or now > last),
            "SAMPLE_CLOCK_OR_GAP",
        )
        sample = process_sample(os.getpid())
        identities = sample["identity"]
        need(
            any(p == self.child.pid for p, _ in identities)
            or self.child.poll() is not None,
            "MONITOR_CHILD_UNSEEN",
        )
        rss = sample["rss_bytes"]
        free = shutil.disk_usage(self.work).free
        need(0 < rss <= 3 * GIB, "RSS_BOUND")
        need(free >= DISK_RESERVE, "DISK_RESERVE")
        need(len(self.samples) < 12_000, "SAMPLE_BOUND")
        # Limit cumulative retained identities even under process churn.
        self.identities.update(
            (pid, started)
            for pid, (_, _, started) in proc_session(self.child.pid).items()
        )
        need(len(self.identities) <= 512, "IDENTITY_BOUND")
        self.samples.append((now, rss, free))

    @staticmethod
    def _signal_session(session_id, sig):
        seen = {}
        for pid, (state, group, started) in proc_session(session_id).items():
            if state != "Z":
                seen.setdefault(group, []).append((pid, started))
        for group, members in seen.items():
            current = proc_session(session_id)
            if not any(
                pid in current and current[pid][1:] == (group, started)
                for pid, started in members
            ):
                continue
            with contextlib.suppress(ProcessLookupError):
                os.killpg(group, sig)

    @classmethod
    def reap_owned(cls, child):
        """Reap a known Popen created by this supervisor with start_new_session."""
        session_id = child.pid
        if child.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                # Do not signal a foreign or parent process group.
                if os.getsid(session_id) != session_id:
                    child.kill()
                    child.wait(timeout=2)
                    need(False, "CHILD_SESSION")
        for sig, seconds in ((None, 0), (signal.SIGTERM, 1), (signal.SIGKILL, 2)):
            if sig is not None:
                cls._signal_session(session_id, sig)
            end = time.monotonic() + seconds
            while True:
                leader_gone = child.poll() is not None
                if leader_gone and not proc_session(session_id):
                    return
                if time.monotonic() >= end:
                    break
                time.sleep(0.025)
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(timeout=0.1)
        need(False, "CHILD_SESSION_NOT_REAPED")

    def close(self):
        """Reap the leader and independently require an empty dedicated session."""
        if not self.reaped:
            self.reap_owned(self.child)
            self.reaped = True

    def summary(self):
        need(self.reaped, "CHILD_NOT_REAPED")
        need(bool(self.samples), "EMPTY_SAMPLES")
        blob = json.dumps(self.samples, separators=(",", ":")).encode()
        return {
            "sample_sha256": hashlib.sha256(blob).hexdigest(),
            "sample_count": len(self.samples),
            "peak_tree_rss_bytes": max(p[1] for p in self.samples),
            "min_free_disk_bytes": min(p[2] for p in self.samples),
            "session_empty_after_wait": True,
            "observed_process_identities": len(self.identities),
        }
