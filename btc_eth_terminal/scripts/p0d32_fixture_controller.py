"""Synthetic-only composition of a sealed prefix, fences and owned-child close."""

from __future__ import annotations

import time
from pathlib import Path

from p0d32_fixture_ready import has_fixture_ready_prefix
from p0d32_offline_policy import clock_fence, intake_fence, startup_fence
from p0d32_shutdown import ShutdownUnverified, close_owned_session


class FixtureController:
    """No transport. Start the clock only after sealed synthetic evidence."""

    def __init__(self, archive, *, start_ns, free_bytes, clock=time.monotonic_ns):
        self._archive = Path(archive)
        self._clock = clock
        self._start_ns = start_ns
        self._last_ns = None
        self._ready_ns = None
        self._reason = startup_fence(free_bytes)
        self._closed = False

    @property
    def ready_ns(self):
        return self._ready_ns

    @property
    def reason(self):
        return self._reason

    def _sample(self):
        return self._evaluate(self._clock())

    def _evaluate(self, now):
        if self._reason is not None:
            return self._reason
        if self._last_ns is not None and (
            type(now) is not int or now < self._last_ns
        ):
            self._reason = "D32_INVALID_CLOCK"
        else:
            self._reason = clock_fence(self._start_ns, now, self._ready_ns)
        if self._reason is None:
            self._last_ns = now
        return self._reason

    def accept_fixture_ready(self, manifest_sha, through):
        if self._sample() is not None:
            return False
        if self._ready_ns is not None:
            self._reason = "D32_READY_REISSUED"
            return False
        verified = has_fixture_ready_prefix(self._archive, manifest_sha, through)
        now = self._clock()
        if self._evaluate(now) is not None:
            return False
        if not verified:
            self._reason = "D32_READY_EVIDENCE"
            return False
        # Anchor at the parent witness, not at time claimed by the writer.
        self._ready_ns = now
        return True

    def fence_status(self):
        return self._sample()

    def admit_fixture_record(self, **prospective):
        if self._sample() is None:
            try:
                self._reason = intake_fence(**prospective)
            except TypeError:
                self._reason = "D32_INVALID_COUNTER"
        return self._reason is None

    def close_fixture(self, child, *, escalate_ns, hard_ns):
        if self._reason is None or self._closed:
            raise ShutdownUnverified("D32_FIXTURE_CLOSE_STATE")
        # Even a failed close consumes this controller's attempt.
        self._closed = True
        receipt = close_owned_session(
            child, escalate_ns=escalate_ns, hard_ns=hard_ns
        )
        return {
            "synthetic_only": True,
            "market_observation_verified": False,
            "qualification_verified": False,
            "fence_reason": self._reason,
            "shutdown_receipt": receipt,
        }
