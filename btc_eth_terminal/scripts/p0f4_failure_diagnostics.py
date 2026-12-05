"""Loss-bounded operational diagnostics; never publish private source data."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from independent_soak_replay import strict_json
from p0f4_offline_policy import PolicyRejected
from q293_b4_diagnostics import fault_class, validate_duplicate_snapshot

TOKEN = re.compile(r"[A-Z][A-Z0-9_]{2,63}")
SAFE_CODES = {
    "P0F2_IPC_ACCEPT",
    "P0F2_IPC_PEER",
    "P0F2_SOURCE_GAP",
    "P0F2_F4_EARLY_EOF",
    "P0F2_TRUNCATED_TAP",
    "P0F2_STATE_AGE",
    "P0F2_OBSERVER_DEGRADED",
    "P0F2_OBSERVER_SEQUENCE",
    "P0F2_FINAL_OBSERVER",
    "P0F2_STREAM_BOUND",
    "P0F2_BUFFER_BOUND",
    "P0F2_FRAME_BOUND",
    "P0F4_SEGMENT_LEASE_NOT_READY",
    "P0F4_LEASE_OPEN",
    "P0F4_LEASE_SESSION",
    "P0F4_LEASE_ROTATION",
    "P0F4_SEGMENT_NATIVE_DRAIN",
    "P0F4_SEGMENT_CLIENT",
    "P0F4_SEGMENT_EXACT_PARITY",
    "P0F4_SEGMENT_INCOMPLETE_BEFORE_EOF",
    "P0F4_SEGMENT_ROTATION",
    "P0F4_SEGMENT_READY_TIMEOUT",
    "P0F4_SEGMENT_CLOSE_ANCHOR_LATE",
    "P0F4_SEGMENT_SOCKET_DRAIN",
    "P0F4_SEGMENT_OPEN_LATE",
    "P0F3_SSE_TRUNCATED",
    "P0F4_SEGMENT_PREMATURE_EOF",
    "P0F4_SEGMENT_EOF_BEFORE_CLOSE_ANCHOR",
    "P0F4_SEGMENT_PEER_DEADLINE",
    "P0F4_SEGMENT_PEER_SOCKET_TIMEOUT",
    "P0F4_SEGMENT_NATIVE_ROTATION",
    "P0F4_PROCESS_DEADLINE",
    "P0F4_SAMPLE_CLOCK_OR_GAP",
    "P0F4_DISK_RESERVE",
    "P0F4_RSS_BOUND",
    "P0F4_SUPERVISOR_EXIT",
    "P0F4_SUPERVISOR_LOG_BOUND",
    "P0F4_CHILD_SESSION_NOT_REAPED",
    "P0F4_CLOCK_MARKERS_REQUIRED",
    "P0F4_SUPERVISED_TAP_SPAN",
    "P0F4_ENTRY_FINAL_WITNESS",
    "P0F4_ACTIONS_LOCK_NOT_CONFIRMED",
    "P0F4_ATTEMPT_EXPIRED_OR_EARLY",
    "P0F4_DISPATCH_RECOMPUTED_PROOF",
    "SEQUENCE_GAP",
    "DUP_SNAPSHOT",
    "HEARTBEAT_COUNTER_GAP",
    "STALE_FEED",
    "FIRST_HEARTBEAT_TIMEOUT",
    "HEARTBEAT_STALE_FORCE_CLOSE",
    "P0F4_TAP_TRANSPORT_LOST",
    "SIZE_CAP",
    "NONRECOVERABLE_STORAGE_LIMIT",
    "P0F4_FIRST_SOURCE_FAULT",
    "DURATION_REACHED",
    "SIGTERM_QUARANTINE",
    "SIGINT_QUARANTINE",
    "STARTUP_READY_TIMEOUT_QUARANTINE",
}
PHASES = {
    "private_setup",
    "receiver_monitor",
    "gateway_final",
    "archive_audit",
    "receipt_final",
    "unknown",
}
DIAG_MAX_MANIFEST = 1_000_000


def allowed_codes(value):
    return sorted({s for s in TOKEN.findall(str(value)[:512]) if s in SAFE_CODES})


def exception_codes(exc):
    seen = set()
    out = set()
    for _ in range(5):
        if exc is None or id(exc) in seen:
            break
        seen.add(id(exc))
        out.update(allowed_codes(exc))
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return sorted(out)[:8]


def duplicate_snapshot_kind(manifest):
    """Return only a same-socket subtype, never raw frames or event identifiers."""
    try:
        if (
            manifest["finished"] is not True
            or manifest["finish_reason"] != "P0F4_FIRST_SOURCE_FAULT"
            or manifest["orders_enabled"] is not False
            or type(manifest["total_reconnects"]) is not int
            or manifest["total_reconnects"] != 0
            or type(manifest["connections"]) is not list
            or type(manifest["faults"]) is not list
        ):
            return None
        (conn,) = manifest["connections"]
        (fault,) = manifest["faults"]
        if (
            type(conn["id"]) is not int
            or conn["id"] != 0
            or type(fault["connection_id"]) is not int
            or fault["connection_id"] != conn["id"]
            or fault_class(fault["reason"]) != "DUP_SNAPSHOT"
            or conn["integrity_fault"] is not True
            or conn["state"] != "QUARANTINED"
        ):
            return None
        row = validate_duplicate_snapshot(conn, conn["duplicate_snapshot_receipt"])
        p = row["product"]
        committed = row["already_committed_snapshot"]
        if (
            row["previous_committed_sequence"] != conn["last_sequence"]
            or committed is not conn["snapshots"][p]
            or row["prior_updates"] != conn["updates"][p]
            or (not committed and (row["event_index"] == 0 or row["prior_updates"]))
        ):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return {
        "product": p,
        "kind": "AFTER_COMMITTED_SNAPSHOT" if committed else "WITHIN_ONE_ENVELOPE",
        "network_root_cause_proven": False,
    }


def producer_summary(work):
    """Read only the bounded manifest and disclose allowlisted classifications."""
    try:
        work = Path(work)
        folder = work / "soak_evidence"
        roots = list(folder.iterdir())
        if len(roots) != 1:
            return {"manifest_present": False}
        source = roots[0] / "manifest.json"
        if source.resolve(strict=True) != source:
            return {"manifest_present": False}
        with os.fdopen(
            os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK),
            "rb",
        ) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return {"manifest_present": False}
            raw = stream.read(DIAG_MAX_MANIFEST + 1)
        if not 0 < len(raw) <= DIAG_MAX_MANIFEST:
            return {"manifest_present": False}
        result = strict_json(raw)
        if not isinstance(result, dict):
            return {"manifest_present": False}
    except (OSError, ValueError, TypeError):
        return {"manifest_present": False}
    summary = {
        "manifest_present": True,
        "finished": result.get("finished") is True,
        "finish_codes": allowed_codes(result.get("finish_reason")),
        "producer_fault_codes": allowed_codes(
            " ".join(
                item["reason"][:150]
                for item in result.get("faults", [])[:4]
                if isinstance(item, dict) and isinstance(item.get("reason"), str)
            )
        )
        if isinstance(result.get("faults"), list)
        else [],
    }
    if "DUP_SNAPSHOT" in summary["producer_fault_codes"]:
        detail = duplicate_snapshot_kind(result)
        if detail is not None:
            summary["duplicate_snapshot"] = detail
    return summary


class EntryFailure(PolicyRejected):
    def __init__(self, phase, exc, work):
        super().__init__("P0F4_ENTRY_ATTEMPT_FAILED")
        self.diagnostic = {
            "phase": phase if phase in PHASES else "unknown",
            "codes": exception_codes(exc),
            "producer": producer_summary(work),
        }
