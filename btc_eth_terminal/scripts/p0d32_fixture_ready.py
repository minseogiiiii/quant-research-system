"""Independent read-only proof of synthetic dual snapshots in a sealed prefix."""

import hashlib
from pathlib import Path

from independent_soak_replay import price, strict_json
from p0d32_offline_policy import FRAME, MESSAGES
from p0f4_failure_diagnostics import (
    DIAG_MAX_ARCHIVED_PREFIX,
    DIAG_MAX_MANIFEST,
    read_diagnostic_file,
)

PRODUCTS = {"BTC-USD", "ETH-USD"}


def _digest(body):
    return hashlib.sha256(body).hexdigest()


def has_fixture_ready_prefix(root, manifest_sha, through):
    """No clock authority: prove only the contents of a pinned fixture prefix."""
    try:
        if type(through) is not int or not 0 <= through < MESSAGES:
            return False
        root = Path(root)
        data = read_diagnostic_file(root / "manifest.json", DIAG_MAX_MANIFEST)
        if _digest(data) != manifest_sha:
            return False
        manifest = strict_json(data)
        if (
            manifest["synthetic_fixture"] is not True
            or manifest["finished"] is not False
            or manifest["ready_for_research"] is not False
            or manifest["orders_enabled"] is not False
            or manifest["messages"] != through + 1
            or type(manifest["messages"]) is not int
            or type(manifest["chunks"]) is not list
        ):
            return False
        (conn,) = manifest["connections"]
        if (
            type(conn["id"]) is not int
            or conn["id"] != 0
            or type(conn["last_sequence"]) is not int
            or conn["last_sequence"] != through
            or type(conn["messages"]) is not int
            or conn["messages"] != through + 1
        ):
            return False
        budget = DIAG_MAX_ARCHIVED_PREFIX
        seq = 0
        snapshots = set()
        last_mono = -1
        for idx, chunk in enumerate(manifest["chunks"]):
            size = chunk["archived_line_bytes"]
            expected = f"chunks/chunk_{idx:05d}_conn_000.jsonl"
            if (
                chunk["file"] != expected
                or type(chunk["connection_id"]) is not int
                or chunk["connection_id"] != 0
                or type(chunk["first_sequence"]) is not int
                or chunk["first_sequence"] != seq
                or type(size) is not int
                or not 0 < size <= min(FRAME, budget)
            ):
                return False
            body = read_diagnostic_file(root / expected, size)
            if len(body) != size or _digest(body) != chunk["archive_sha256"]:
                return False
            budget -= size
            if not body.endswith(b"\n"):
                return False
            count = body.count(b"\n")
            if (
                type(chunk["messages"]) is not int
                or type(chunk["last_sequence"]) is not int
                or count != chunk["messages"]
                or chunk["last_sequence"] != seq + count - 1
                or chunk["last_sequence"] > through
            ):
                return False
            for line in body[:-1].split(b"\n"):
                env = strict_json(line)
                raw = env["raw_text"].encode()
                mono_s = env["local_monotonic_ns"]
                if (
                    type(env["connection_id"]) is not int
                    or env["connection_id"] != 0
                    or _digest(raw) != env["sha256"]
                    or type(mono_s) is not str
                    or not 0 < len(mono_s) <= 20
                    or not mono_s.isascii()
                    or not mono_s.isdecimal()
                ):
                    return False
                mono = int(mono_s)
                if mono <= last_mono:
                    return False
                last_mono = mono
                wire = strict_json(raw)
                if type(wire["sequence_num"]) is not int or wire["sequence_num"] != seq:
                    return False
                seq += 1
                if wire["channel"] == "l2_data":
                    if type(wire["events"]) is not list or not wire["events"]:
                        return False
                    for event in wire["events"]:
                        product = event["product_id"]
                        if (
                            product not in PRODUCTS
                            or type(event["updates"]) is not list
                            or not event["updates"]
                        ):
                            return False
                        if event["type"] == "snapshot" and product not in snapshots:
                            snapshots.add(product)
                        elif event["type"] != "update" or product not in snapshots:
                            return False
                        # A valid hash only proves the bytes; a nonempty list
                        # alone is not book-level evidence.
                        for level in event["updates"]:
                            if type(level) is not dict or level["side"] not in (
                                "bid", "offer"
                            ):
                                return False
                            price(level["price_level"])
                            price(level["new_quantity"], zero=event["type"] == "update")
                elif wire["channel"] not in {
                    "heartbeats", "subscriptions", "market_trades"
                }:
                    return False
        return seq == through + 1 and snapshots == PRODUCTS
    except (AttributeError, KeyError, OSError, RecursionError, TypeError, ValueError):
        return False
