"""P0-E4 independent sealed quarantine witness, not a research admission gate."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from audit_soak import audit
from independent_soak_replay import parse_utc, replay, strict_json
from q293_epoch_audit import identity, scan
from v35_archive_ingress import ArchiveRejected, verify_capture

VARIANT = "P0E_QUARANTINE_EPOCH_WRITER"
MAX_MANIFEST = 1_000_000
MAX_BYTES = 1024**3
MAX_MESSAGES = 200_000
SUPERVISED_SECONDS = 1800
SUPERVISED_BYTES = 500_000_000


def need(ok, reason):
    if not ok:
        raise ValueError("P0E4_" + reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def pinned(path, size, pin):
    before = identity(path)
    need(0 < before[2] <= size, "FILE_BOUND")
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    need(identity(path) == before and sha(raw) == pin, "FILE_PIN")
    return raw


def verify(root, pin, *, fixture):
    """Existing short/fixture audit; the real preflight remains capped at 180s."""
    return _verify(root, pin, fixture=fixture, supervised=False)


def verify_supervised_30m(root, pin):
    """Distinct fixed read-only quarantine audit, never a launch or admission."""
    return _verify(root, pin, fixture=False, supervised=True)


def _verify(root, pin, *, fixture, supervised):
    root = Path(root)
    need(
        root.is_absolute() and root.is_dir()
        and not any(p.is_symlink() for p in (root, *root.parents)),
        "ROOT",
    )
    path = root / "manifest.json"
    raw = pinned(path, MAX_MANIFEST, pin)
    m = strict_json(raw)
    need(
        type(fixture) is bool and m["synthetic_fixture"] is fixture
        and m.get("synthetic_fixture_never_admit", False) is fixture
        and m["source_authentication"] == (
            "SYNTHETIC_FIXTURE_NO_EXCHANGE_ATTESTATION" if fixture
            else "PUBLIC_WEBSOCKET_NO_SIGNED_EXCHANGE_ATTESTATION"
        ),
        "SOURCE_MODE",
    )
    need(
        m["adapter_variant"] == VARIANT
        and m["production_candidate_never_admit"] is True
        and m["finished"] is True
        and m["status"] == "CAPTURE_INCOMPLETE_OR_INVALID"
        and all(m[k] is False for k in (
            "ready_for_research", "orders_enabled", "strategy_execution_enabled",
            "executable_alpha_verified",
            "point_in_time_historical_availability_verified",
        )),
        "QUARANTINE",
    )
    connections, chunks, faults = m["connections"], m["chunks"], m["faults"]
    need(
        type(connections) is list and 1 <= len(connections) <= 4
        and type(chunks) is list and 1 <= len(chunks) <= 20_000
        and type(m["messages"]) is int and 0 < m["messages"] <= MAX_MESSAGES
        and all(type(c["archived_line_bytes"]) is int
                and 0 < c["archived_line_bytes"] <= 32_000_000 for c in chunks)
        and sum(c["archived_line_bytes"] for c in chunks) <= MAX_BYTES,
        "ARCHIVE_BOUND",
    )
    need(
        type(faults) is list and len(faults) <= len(connections)
        and [c["id"] for c in connections] == list(range(len(connections)))
        and m["total_reconnects"] == len(connections) - 1
        and [f["connection_id"] for f in faults] == [
            c["id"] for c in connections if c["integrity_fault"] is True
        ]
        and all(c["integrity_fault"] is True for c in connections[:-1]),
        "FAULT_INVENTORY",
    )
    if supervised:
        verify_supervised_metadata(m)
    else:
        need("p0f4_supervised_duration" not in m, "SUPERVISED_SCOPE")
    ready = [c["first_ready_utc"] for c in connections if c["became_ready"]]
    need(
        bool(ready) and m["capture_window_start_ready_utc"] == ready[0]
        and m["capture_window_target_seconds"] == m["required_duration_seconds"]
        and (supervised or fixture or 15 <= m["required_duration_seconds"] <= 180)
        and parse_utc(m["sampled_from_utc"]) <= parse_utc(ready[0])
        <= parse_utc(m["finished_at_utc"]),
        "READY_CLOCK",
    )
    if m["finish_reason"] == "DURATION_REACHED":
        need(
            (parse_utc(m["finished_at_utc"]) - parse_utc(ready[0])).total_seconds()
            >= m["required_duration_seconds"],
            "EARLY_DURATION",
        )

    retained = {}
    rejected = []
    for c in connections:
        cid = c["id"]
        r = c.get("rejected_raw_receipt")
        if r is None:
            need("duplicate_snapshot_receipt" not in c, "DUPLICATE_NO_RAW")
            continue
        need(
            c["integrity_fault"] is True
            and r["schema"] == "p0e_rejected_raw_v1" and r["connection_id"] == cid
            and type(r["raw_bytes"]) is int and r["raw_bytes"] >= 0
            and type(r["raw_sha256"]) is str
            and re.fullmatch(r"[0-9a-f]{64}", r["raw_sha256"]) is not None,
            "REJECTED_SCHEMA",
        )
        need(r["status"] == "RETAINED", "REJECTED_RAW_NOT_RETAINED")
        name = r["file"]
        need(
            type(name) is str and re.fullmatch(
                rf"rejected_{cid}_[0-9a-f-]{{36}}\.txt", name
            ) is not None and name not in retained
            and 0 < r["retained_bytes"] == r["raw_bytes"] <= 9_000_000,
            "REJECTED_PATH",
        )
        data = pinned(root / name, 9_000_000, r["raw_sha256"])
        need(len(data) == r["raw_bytes"], "REJECTED_SIZE")
        retained[name] = (r["raw_sha256"], len(data))
        reason = next(f["reason"] for f in faults if f["connection_id"] == cid)
        duplicate = c.get("duplicate_snapshot_receipt")
        if duplicate is not None:
            wire = strict_json(data)
            ev = wire["events"][duplicate["event_index"]]
            need(
                "DUP_SNAPSHOT" in reason
                and duplicate["schema"] == "q294_dup_snapshot_v1"
                and duplicate["connection_id"] == cid
                and duplicate["previous_committed_sequence"] == c["last_sequence"]
                and duplicate["sequence"] == wire["sequence_num"] == c["messages"]
                and duplicate["raw_sha256"] == r["raw_sha256"]
                and wire["channel"] == "l2_data" and ev["type"] == "snapshot"
                and ev["product_id"] == duplicate["product"]
                and duplicate["event_count"] == len(wire["events"])
                and duplicate["level_count"] == len(ev["updates"])
                and duplicate["same_socket"] is True
                and duplicate["root_cause_proven"] is False,
                "DUPLICATE_RECEIPT",
            )
        if "SEQUENCE_GAP" in reason:
            wire = strict_json(data)
            seq = wire.get("sequence_num")
            need(type(seq) is not int or seq != c["messages"], "GAP_RECEIPT")
        rejected.append({"connection": cid, "sha256": r["raw_sha256"],
                         "bytes": len(data)})
    need(sum(v[1] for v in retained.values()) <= 36_000_000, "REJECTED_TOTAL")
    need(
        {p.name for p in root.iterdir()} == {"manifest.json", "chunks"} | set(retained),
        "ROOT_INVENTORY",
    )
    first = audit(root)
    second = replay(root)
    third = scan(root, pin, "primary")
    need(
        first["status"] == "ARCHIVED_BUT_NOT_ADMITTED"
        and first["eligible_for_point_in_time_feature_research"] is False
        and second["status"] == "INDEPENDENT_SOURCE_REPLAY_ONLY"
        and first["message_count"] == second["messages"]
        == third["sealed_messages"] == m["messages"]
        and first["chunk_count"] == second["chunks"] == third["sealed_chunks"]
        == len(chunks)
        and first["connection_count"] == second["connections"]
        == len(third["epochs"]) == len(connections)
        and first["books_final"] == second["books_final"]
        and third["unsealed_entries_excluded"] == 0
        and not third["manifest_tmp_excluded"],
        "REPLAY_PARITY",
    )
    for c, e in zip(connections, third["epochs"], strict=True):
        need(
            c["id"] == e["connection"] and c["messages"] == e["messages"]
            and c["heartbeat_count"] == e["heartbeat_messages"],
            "EPOCH_COUNTS",
        )
    need(
        all(b["first_monotonic_ns"] > a["last_monotonic_ns"]
            for a, b in zip(third["epochs"][:-1], third["epochs"][1:], strict=True)),
        "CROSS_EPOCH_CLOCK",
    )
    final = third["epochs"][-1]["book_sha256"]
    need(final == {k: v["sha256"] for k, v in first["books_final"].items()},
         "BOOK_DIGEST_PARITY")
    # A retained rejected packet must never also be present in its sealed epoch.
    deny = {(r["connection"], r["sha256"]) for r in rejected}
    if deny:
        for ch in chunks:
            with (root / ch["file"]).open("rb") as stream:
                while line := stream.readline(18_000_001):
                    need(len(line) <= 18_000_000, "LINE_BOUND")
                    env = strict_json(line)
                    need((env["connection_id"], env["sha256"]) not in deny,
                         "REJECTED_IN_ARCHIVE")
    try:
        verify_capture(root, pin)
    except ArchiveRejected as exc:
        need(str(exc) == "P0E_PERMANENT_QUARANTINE", "INGRESS_DENIAL_REASON")
    else:
        raise ValueError("P0E4_INGRESS_NOT_DENIED")
    need(pinned(path, MAX_MANIFEST, pin) == raw, "MANIFEST_CHANGED")
    for name, (digest, size) in retained.items():
        need(len(pinned(root / name, 9_000_000, digest)) == size, "RAW_CHANGED")
    return {
        "schema": "p0e4_quarantine_witness_v1", "manifest_sha256": pin,
        "source_kind": (
            "SYNTHETIC_TEST_ONLY" if fixture else (
                "DECLARED_PUBLIC_SUPERVISED_30M" if supervised
                else "DECLARED_PUBLIC_PREFLIGHT"
            )
        ),
        "messages": m["messages"], "epochs": len(connections), "chunks": len(chunks),
        "rejected_raw_receipts": rejected, "book_sha256": final,
        "three_replay_parity": True, "permanent_ingress_denial": True,
        "market_authentication_verified": False, "research_admitted": False,
        "five_hour_approved": False, "orders_enabled": False,
    }


def verify_supervised_metadata(m):
    chunks = m["chunks"]
    need(
        type(m.get("p0f4_supervised_duration")) is int
        and m["p0f4_supervised_duration"] == SUPERVISED_SECONDS
        and type(m["required_duration_seconds"]) is int
        and m["required_duration_seconds"] == SUPERVISED_SECONDS
        and m["source"] == "wss://advanced-trade-ws.coinbase.com"
        and m["products"] == ["BTC-USD", "ETH-USD"]
        and m["subscribed_channels"] == ["level2", "market_trades", "heartbeats"]
        and m["finish_reason"] == "DURATION_REACHED"
        and len(m["connections"]) == 1
        and m["connections"][0]["integrity_fault"] is False
        and m["faults"] == []
        and type(m["total_reconnects"]) is int and m["total_reconnects"] == 0
        and m["complete_sequence_per_connection"] is True
        and m["all_connections_have_snapshots"] is True,
        "SUPERVISED_SCOPE",
    )
    limits = m["rolling_policy"]
    tel = m["resource_telemetry"]
    need(
        type(m["bytes"]) is int and 0 < m["bytes"] <= SUPERVISED_BYTES
        and 0 < sum(c["archived_line_bytes"] for c in chunks) <= SUPERVISED_BYTES
        and all(type(v) is int and v == SUPERVISED_BYTES for v in (
            limits["raw_budget_bytes"], limits["archived_jsonl_budget_bytes"],
            tel["archive_budget_bytes"],
        ))
        and type(tel["disk_reserve_bytes"]) is int
        and tel["disk_reserve_bytes"] == 4 * 1024**3,
        "SUPERVISED_CAPS",
    )
