"""Encode a reserved qualification scope for a private inherited pipe."""

from __future__ import annotations

import json
import os
import time

from p0f4_capacity import capacity
from p0f4_offline_policy import DURATION, need
from p0f4_one_shot import consume_once

MAX_FRAME = 512


def reserve_receiver_scope(ledger, approved, observed, *, runtime_receipt_sha):
    """Burn the approved attempt first; encode only a parent-bound control frame."""
    now = int(time.time())
    consume_once(
        ledger,
        approved,
        observed,
        runtime_receipt_sha=runtime_receipt_sha,
        now_s=now,
    )
    cap = capacity()
    frame = {
        "schema": "p0f4_parent_receiver_scope_v1",
        "head_sha": observed.head_sha,
        "run_id": str(observed.run_id),
        "runtime_sha": runtime_receipt_sha,
        "parent_pid": os.getpid(),
        "expires_s": min(approved.before_s, now + 30),
        "duration_s": DURATION,
        "byte_limit": cap["total_encoded_line_bytes"],
        "line_limit": cap["encoded_line_bytes"],
        "message_limit": cap["messages"],
        "reconnect_limit": 0,
        "orders_enabled": False,
    }
    raw = (json.dumps(frame, sort_keys=True, separators=(",", ":")) + "\n").encode(
        "ascii"
    )
    need(0 < len(raw) <= MAX_FRAME, "RECEIVER_SCOPE_BOUND")
    return raw
