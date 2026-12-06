"""Read-only proof of a bounded synthetic loopback archive after clean close."""

import hashlib
from pathlib import Path

from independent_soak_replay import strict_json
from p0f4_failure_diagnostics import DIAG_MAX_MANIFEST, read_diagnostic_file

_MAX_ROWS = 128
_MAX_ROW_BYTES = 8192
_MAX_ARCHIVE_BYTES = _MAX_ROWS * _MAX_ROW_BYTES


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def verified_loopback_close(root, wire_lines, ack_hashes, expected_bytes):
    """Cross-check controller-side inputs/ACKs against disk; no authority."""
    try:
        return _verify(Path(root), wire_lines, ack_hashes, expected_bytes)
    except (AttributeError, KeyError, OSError, RecursionError, TypeError, ValueError):
        return False


def _verify(root, wire_lines, hashes, expected_bytes):
    if (
        type(expected_bytes) is not int
        or not 0 < expected_bytes <= _MAX_ARCHIVE_BYTES
        or not 2 <= len(wire_lines) == len(hashes) <= _MAX_ROWS
        or any(
            type(wire) is not bytes or not 0 < len(wire) <= _MAX_ROW_BYTES
            for wire in wire_lines
        )
    ):
        return False
    manifest = strict_json(
        read_diagnostic_file(root / "manifest.json", DIAG_MAX_MANIFEST)
    )
    rows = len(wire_lines)
    exact = {
        "synthetic_fixture": True,
        "production_candidate_never_admit": True,
        "finished": True,
        "ready_for_research": False,
        "orders_enabled": False,
        "total_reconnects": 0,
        "messages": rows,
        "bytes": sum(map(len, wire_lines)),
        "finish_reason": "SIGTERM_QUARANTINE",
    }
    if any(
        type(manifest[key]) is not type(val) or manifest[key] != val
        for key, val in exact.items()
    ):
        return False
    (conn,) = manifest["connections"]
    if (
        type(conn["id"]) is not int
        or conn["id"] != 0
        or type(conn["last_sequence"]) is not int
        or conn["last_sequence"] != rows - 1
        or type(conn["messages"]) is not int
        or conn["messages"] != rows
        or conn["state"] != "DISCONNECTED"
        or conn["integrity_fault"] is not False
        or manifest["faults"] != []
    ):
        return False
    if manifest["resource_telemetry"]["archived_jsonl_bytes"] != expected_bytes:
        return False
    offset = observed = 0
    for idx, ch in enumerate(manifest["chunks"]):
        name = f"chunks/chunk_{idx:05d}_conn_000.jsonl"
        size = ch["archived_line_bytes"]
        if (
            ch["file"] != name
            or type(size) is not int
            or not 0 < size <= expected_bytes - observed
            or type(ch["connection_id"]) is not int
            or ch["connection_id"] != 0
            or type(ch["first_sequence"]) is not int
            or ch["first_sequence"] != offset
        ):
            return False
        data = read_diagnostic_file(root / name, size)
        if (
            len(data) != size
            or not data.endswith(b"\n")
            or _sha(data) != ch["archive_sha256"]
        ):
            return False
        lines = data.splitlines(keepends=True)
        if (
            type(ch["messages"]) is not int
            or len(lines) != ch["messages"]
            or type(ch["last_sequence"]) is not int
            or ch["last_sequence"] != offset + len(lines) - 1
        ):
            return False
        for line in lines:
            if (
                offset >= rows
                or len(line) > _MAX_ROW_BYTES
                or _sha(line) != hashes[offset]
            ):
                return False
            row = strict_json(line)
            wire = row["raw_text"].encode()
            if (
                type(row["connection_id"]) is not int
                or row["connection_id"] != 0
                or wire != wire_lines[offset]
                or _sha(wire) != row["sha256"]
            ):
                return False
            offset += 1
        observed += size
    return offset == rows and observed == expected_bytes
