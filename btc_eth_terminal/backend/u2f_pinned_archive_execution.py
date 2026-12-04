"""Read-only pinned archive adapter, no market truth or OOS authorization."""
from __future__ import annotations

import hashlib
from pathlib import Path

from f4_order_flow import read_packets
from f5_independent_clock import read_independent
from independent_soak_replay import replay, strict_json
from u2b_model_evidence import PRE_PACKET_LEFT_CLOSED
from u2d_f7_execution_evidence import MAX_PACKETS, MAX_SOURCE_BYTES, execute
from v35_archive_ingress import MAX_MANIFEST_BYTES, verify_capture


def require(ok, reason):
    if not ok:
        raise ValueError("U2F_" + reason)


def manifest_bytes(root, pin):
    path = root / "manifest.json"
    require(path.is_file() and not path.is_symlink(), "MANIFEST_PATH")
    with path.open("rb") as stream:
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    require(
        0 < len(raw) <= MAX_MANIFEST_BYTES
        and hashlib.sha256(raw).hexdigest() == pin,
        "MANIFEST_PIN",
    )
    return raw


def run(
    root, pin, product, policy=None, *, fixture=False, receiver_clock_witness=False,
):
    """Trusted operator selects local sealed archive and independent manifest pin."""
    root = Path(root)
    require(
        root.is_absolute() and root.is_dir()
        and not any(p.is_symlink() for p in (root, *root.parents)),
        "ROOT",
    )
    raw = manifest_bytes(root, pin)
    manifest = strict_json(raw)
    require(type(manifest) is dict, "MANIFEST_SCHEMA")
    require(type(fixture) is bool, "FIXTURE_MODE")
    require(
        manifest.get("synthetic_fixture", False) is fixture
        and manifest.get("synthetic_fixture_never_admit", False) is fixture,
        "FIXTURE_LABEL",
    )
    chunks = manifest.get("chunks")
    require(
        type(chunks) is list and 1 <= len(chunks) <= 512
        and all(
            type(c) is dict
            and type(c.get("archived_line_bytes")) is int
            and 0 < c["archived_line_bytes"] <= 18_500_000
            for c in chunks
        )
        and sum(c["archived_line_bytes"] for c in chunks) <= MAX_SOURCE_BYTES
        and type(manifest.get("messages")) is int
        and 0 < manifest["messages"] <= MAX_PACKETS,
        "BOUNDED_ARCHIVE",
    )
    cert = verify_capture(root, pin)
    require(
        cert["source_eligible_for_state_replay"] and cert["connections"] == 1,
        "SINGLE_ADMITTED_EPOCH",
    )
    witness = replay(root)
    require(
        witness["status"] == "INDEPENDENT_SOURCE_REPLAY_ONLY"
        and witness["messages"] == cert["messages"]
        and witness["chunks"] == cert["chunks"]
        and witness["connections"] == 1,
        "INDEPENDENT_REPLAY",
    )
    passes = []

    def factory():
        reader = (read_packets, read_independent)[len(passes)]
        count = 0
        for packet in reader(root, manifest):
            count += 1
            yield packet
        require(count == cert["messages"], "PACKET_COUNT")
        passes.append(count)

    result = execute(
        factory, product, policy, return_clock=PRE_PACKET_LEFT_CLOSED,
        receiver_clock_witness=receiver_clock_witness,
    )
    require(passes == [cert["messages"]] * 2, "PARSER_PASSES")
    require(manifest_bytes(root, pin) == raw, "MANIFEST_CHANGED")
    require(verify_capture(root, pin) == cert, "INGRESS_CHANGED")
    return {
        "schema": "u2f_pinned_archive_execution_v1",
        "source_kind": "SYNTHETIC_TEST_ONLY" if fixture else "PINNED_ARCHIVE",
        "source_manifest_sha256": pin,
        "source_messages": cert["messages"],
        "source_chunks": cert["chunks"],
        "source_connections": cert["connections"],
        "independent_books_final": witness["books_final"],
        "archive_envelope_verified": True,
        "independent_replay_completed": True,
        "independent_packet_parser_parity": True,
        "execution": result,
        "source_authentication_verified": False,
        "point_in_time_availability_verified": False,
        "actual_fills_verified": False,
        "oos_approved": False,
        "research_admitted": False,
        "executable_alpha_verified": False,
        "orders_enabled": False,
    }
