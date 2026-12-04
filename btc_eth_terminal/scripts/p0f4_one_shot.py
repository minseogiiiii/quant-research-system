"""Persistent reservation for one bounded qualification attempt. No launcher."""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import asdict, dataclass
from pathlib import Path

from p0f4_offline_policy import DURATION, PRODUCTS, PolicyRejected, exact_int, need

REPOSITORY = "minseogiiiii/quant-research-system"
DEVELOPMENT_REF = "refs/heads/development/p0f4-offline-policy-20261204"
MAX_ADMISSION_WINDOW_SECONDS = 900
MAX_ENVELOPE_INTEGER = 2**63 - 1
HEX40 = re.compile(r"[0-9a-f]{40}")
HEX64 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Envelope:
    """Construct internally from trusted orchestration, not request payloads."""

    repository: str
    ref: str
    head_sha: str
    run_id: int
    run_attempt: int


@dataclass(frozen=True)
class Reservation:
    """Specific non-reusable scope already approved outside this module."""

    scope_id: str
    envelope: Envelope
    runtime_receipt_sha: str
    not_before_s: int
    before_s: int
    duration_s: int = DURATION
    products: tuple[str, ...] = tuple(sorted(PRODUCTS))
    max_reconnects: int = 0
    orders_enabled: bool = False


def verify_reservation(fixed, observed, runtime_receipt_sha, now_s):
    need(type(fixed) is Reservation and type(observed) is Envelope, "ATTEMPT_SCHEMA")
    for envelope in (fixed.envelope, observed):
        need(
            type(envelope) is Envelope
            and envelope.repository == REPOSITORY
            and envelope.ref == DEVELOPMENT_REF
            and isinstance(envelope.head_sha, str)
            and HEX40.fullmatch(envelope.head_sha),
            "ATTEMPT_TARGET",
        )
        exact_int(envelope.run_id, 1, MAX_ENVELOPE_INTEGER, "ATTEMPT_RUN_ID")
        exact_int(envelope.run_attempt, 1, 1, "ATTEMPT_RUN_ATTEMPT")
    need(fixed.envelope == observed, "ATTEMPT_WRONG_RUN_OR_SOURCE")
    need(
        isinstance(fixed.scope_id, str)
        and HEX64.fullmatch(fixed.scope_id)
        and isinstance(fixed.runtime_receipt_sha, str)
        and HEX64.fullmatch(fixed.runtime_receipt_sha)
        and type(runtime_receipt_sha) is str
        and fixed.runtime_receipt_sha == runtime_receipt_sha,
        "ATTEMPT_PROVENANCE",
    )
    need(
        type(fixed.duration_s) is int
        and fixed.duration_s == DURATION
        and fixed.products == tuple(sorted(PRODUCTS))
        and type(fixed.max_reconnects) is int
        and fixed.max_reconnects == 0
        and fixed.orders_enabled is False,
        "ATTEMPT_SCOPE",
    )
    start = exact_int(fixed.not_before_s, 1, MAX_ENVELOPE_INTEGER - 1, "ATTEMPT_CLOCK")
    end = exact_int(
        fixed.before_s,
        start + 1,
        min(start + MAX_ADMISSION_WINDOW_SECONDS, MAX_ENVELOPE_INTEGER),
        "ATTEMPT_CLOCK",
    )
    exact_int(now_s, start, end - 1, "ATTEMPT_EXPIRED_OR_EARLY")


def consume_once(private_ledger, fixed, observed, *, runtime_receipt_sha, now_s):
    """Reserve on a durable local ledger. Never remove a partially written marker.

    The trusted caller is responsible for obtaining approval and using a persistent
    operator-owned directory. This receipt, by itself, does not authorize a launch.
    """
    verify_reservation(fixed, observed, runtime_receipt_sha, now_s)
    root = Path(private_ledger)
    need(
        root.is_absolute() and root.resolve(strict=True) == root, "ATTEMPT_LEDGER_PATH"
    )
    dirfd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        own = os.fstat(dirfd)
        need(
            own.st_uid == os.getuid() and stat.S_IMODE(own.st_mode) == 0o700,
            "ATTEMPT_LEDGER_PRIVATE",
        )
        payload = {
            "scope": asdict(fixed),
            "consumed_s": now_s,
            "launch_authorized": False,
        }
        data = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        # Burn the approval and the GitHub run independently. Partial failure
        # never grants a reservation and never removes either marker.
        for marker in (
            fixed.scope_id + ".consumed",
            f"run-{observed.run_id}.consumed",
        ):
            try:
                fd = os.open(
                    marker,
                    os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY,
                    0o600,
                    dir_fd=dirfd,
                )
            except FileExistsError as exc:
                raise PolicyRejected("P0F4_ATTEMPT_ALREADY_CONSUMED") from exc
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(dirfd)
    finally:
        os.close(dirfd)
    return {"reservation_consumed": True, "max_attempts": 1, "launch_authorized": False}
