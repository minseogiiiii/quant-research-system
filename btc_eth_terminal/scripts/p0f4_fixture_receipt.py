"""Emit and verify a minimal synthetic F4 receipt; never authorize a launch."""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile

from independent_soak_replay import strict_json
from p0f4_offline_policy import NS, PRODUCTS, WINDOW_SLOTS, exact_int, need
from q293_long_policy import GIB

RECEIPT_NAME = "p0f4-offline-receipt.json"
SCHEMA = "p0f4_offline_fixture_receipt_v1"
FALSE_FLAGS = (
    "raw_included",
    "market_data_collected",
    "live_30m_approved",
    "five_hour_approved",
    "research_admitted",
    "orders_enabled",
)
TRUE_FLAGS = (
    "synthetic",
    "fixture_wall_clock_verified",
    "eof_revocation_verified",
    "tap_archive_byte_parity",
    "three_replay_parity",
    "child_session_empty",
)
KEYS = set(TRUE_FLAGS + FALSE_FLAGS) | {
    "schema",
    "source_sha",
    "run_id",
    "run_attempt",
    "windows",
    "matched_receipts",
    "receiver_ready_span_ns",
    "sealed_line_bytes",
    "sealed_messages",
    "archive_manifest_sha",
    "tap_byte_sha",
    "sample_sha",
    "sample_count",
    "peak_rss_bytes",
}
MAX_RECEIPT = 8_192


def is_hex(value, length):
    return isinstance(value, str) and re.fullmatch(rf"[a-f0-9]{{{length}}}", value)


def verify_receipt(data, *, source_sha, run_id, run_attempt):
    need(isinstance(data, dict) and set(data) == KEYS, "RECEIPT_SCHEMA")
    need(
        data["schema"] == SCHEMA
        and is_hex(source_sha, 40)
        and data["source_sha"] == source_sha,
        "RECEIPT_COMMIT",
    )
    exact_int(run_id, 1, 2**63 - 1, "RECEIPT_RUN")
    exact_int(run_attempt, 1, 100, "RECEIPT_ATTEMPT")
    exact_int(data["run_id"], run_id, run_id, "RECEIPT_RUN")
    exact_int(data["run_attempt"], run_attempt, run_attempt, "RECEIPT_ATTEMPT")
    need(
        all(data[k] is True for k in TRUE_FLAGS)
        and all(data[k] is False for k in FALSE_FLAGS),
        "RECEIPT_FLAGS",
    )
    exact_int(data["windows"], len(WINDOW_SLOTS), len(WINDOW_SLOTS), "RECEIPT_WINDOWS")
    need(
        isinstance(data["matched_receipts"], dict)
        and set(data["matched_receipts"]) == PRODUCTS,
        "RECEIPT_PRODUCTS",
    )
    for matched in data["matched_receipts"].values():
        exact_int(matched, 14, 28_672, "RECEIPT_MATCHES")
    exact_int(data["receiver_ready_span_ns"], 35 * NS, 55 * NS, "RECEIPT_DURATION")
    exact_int(data["sealed_messages"], 1, 200_000, "RECEIPT_MESSAGES")
    exact_int(
        data["sealed_line_bytes"], data["sealed_messages"], 500_000_000, "RECEIPT_BYTES"
    )
    exact_int(data["sample_count"], 2, 12_000, "RECEIPT_SAMPLES")
    exact_int(data["peak_rss_bytes"], 1, 3 * GIB, "RECEIPT_RSS")
    need(
        all(
            is_hex(data[k], 64)
            for k in ("archive_manifest_sha", "tap_byte_sha", "sample_sha")
        ),
        "RECEIPT_SHA",
    )


def encode_receipt(result, *, source_sha, run_id, run_attempt):
    source, segments = result["source"], result["segments"]
    archive, process = result["archive"], result["process"]["fixture_process_witness"]
    need(
        segments["live_30m_approved"] is False
        and segments["orders_enabled"] is False
        and source["research_admitted"] is False
        and source["five_hour_approved"] is False
        and source["orders_enabled"] is False
        and source["witness"]["source_kind"] == "SYNTHETIC_TEST_ONLY"
        and source["witness"]["permanent_ingress_denial"] is True,
        "RECEIPT_SOURCE_SCOPE",
    )
    data = {
        **dict.fromkeys(FALSE_FLAGS, False),
        "synthetic": True,
        "schema": SCHEMA,
        "source_sha": source_sha,
        "run_id": run_id,
        "run_attempt": run_attempt,
        "windows": segments["windows"],
        "matched_receipts": segments["matched_receipts"],
        "fixture_wall_clock_verified": segments["fixture_wall_clock_verified"],
        "eof_revocation_verified": segments["eof_revocation_verified"],
        "tap_archive_byte_parity": archive["tap_archive_byte_parity"],
        "three_replay_parity": source["witness"]["three_replay_parity"],
        "child_session_empty": process["session_empty_after_wait"],
        "receiver_ready_span_ns": source["coverage"]["receiver_ready_span_ns"],
        "sealed_line_bytes": archive["tap"]["bytes"],
        "sealed_messages": archive["tap"]["messages"],
        "archive_manifest_sha": source["witness"]["manifest_sha256"],
        "tap_byte_sha": archive["tap"]["stream_sha256"],
        "sample_sha": process["sample_sha256"],
        "sample_count": process["sample_count"],
        "peak_rss_bytes": process["peak_tree_rss_bytes"],
    }
    verify_receipt(data, source_sha=source_sha, run_id=run_id, run_attempt=run_attempt)
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def verify_fixture_zip(raw, *, zip_sha, source_sha, run_id, run_attempt):
    need(
        is_hex(zip_sha, 64)
        and len(raw) <= MAX_RECEIPT
        and hashlib.sha256(raw).hexdigest() == zip_sha,
        "RECEIPT_ZIP_PIN",
    )
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        need(z.namelist() == [RECEIPT_NAME], "RECEIPT_ZIP_INVENTORY")
        need(0 < z.getinfo(RECEIPT_NAME).file_size <= MAX_RECEIPT, "RECEIPT_ZIP_SIZE")
        need(z.testzip() is None, "RECEIPT_ZIP_CRC")
        data = strict_json(z.read(RECEIPT_NAME))
    verify_receipt(data, source_sha=source_sha, run_id=run_id, run_attempt=run_attempt)
    return data
