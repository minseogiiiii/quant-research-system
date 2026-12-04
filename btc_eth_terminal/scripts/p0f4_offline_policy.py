"""Offline P0-F4 policy and receipt check; does not launch a collector."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

from q293_long_policy import DISK_RESERVE, GIB, budgets

F3_RUN = 47295500365
F3_COMMIT = "ecca62e98a70ebade8cb9245e60e8cea6549c361"
F3_ZIP = "fb0d5ffb4ad32d1f781297afbf4e222ec8694ae279eb5b60f30db0a67eea1447"
PRODUCTS = {"BTC-USD", "ETH-USD"}
WINDOWS = (240,) * 6 + (120,)  # Q18's seven segmented client windows.
WINDOW_SLOTS = tuple((30 + 260 * i, t) for i, t in enumerate(WINDOWS))
DURATION = 1800
NS = 10**9
MAX_ZIP = 32_768


class PolicyRejected(ValueError):
    pass


def need(ok, code):
    if not ok:
        raise PolicyRejected("P0F4_" + code)


def exact_int(value, lo, hi, code):
    need(type(value) is int and lo <= value <= hi, code)
    return value


def make_plan(disk_free):
    raw, archive = budgets(DURATION)
    required = DISK_RESERVE + archive + GIB
    exact_int(disk_free, required, 2**63 - 1, "DISK_PREFLIGHT")
    need(
        WINDOW_SLOTS[-1][0] + WINDOW_SLOTS[-1][1] <= DURATION
        and sum(WINDOWS) == 1560
        and max(WINDOWS) < 300,
        "SSE_WINDOW_PLAN",
    )
    return {
        "duration_seconds": DURATION,
        "process_deadline_seconds": DURATION + 75,
        "raw_budget_bytes": raw,
        "archive_budget_bytes": archive,
        "minimum_start_disk_bytes": required,
        "reserve_disk_bytes": DISK_RESERVE,
        "sse_windows_start_duration_seconds": list(WINDOW_SLOTS),
        "max_rss_bytes": 3 * GIB,
        "max_monitor_gap_ns": NS,
        "live_30m_approved": False,
        "five_hour_approved": False,
        "orders_enabled": False,
    }


def f3_identity(data):
    need(
        data["run_id"] == F3_RUN
        and data["source_sha"] == F3_COMMIT
        and data["schema"] == "p0f3_http_sse_180s_v1"
        and data["status"] == "PASS"
        and all(
            data[k] is False
            for k in (
                "synthetic",
                "orders_enabled",
                "research_admitted",
                "thirty_minute_approved",
                "five_hour_approved",
                "raw_archive_uploaded",
            )
        )
        and all(
            data[k] is True
            for k in (
                "http_sse_parity_verified",
                "actual_live_observer_parity_verified",
                "tap_archive_byte_parity",
                "tap_book_parity",
            )
        ),
        "F3_IDENTITY",
    )
    source, gateway, tap = data["source"], data["gateway"], data["tap"]
    need(
        source["single_connection_window_verified"] is True
        and source["witness"]["three_replay_parity"] is True
        and tap["source_gaps"] == 0
        and tap["pid_uid_bound"] is True
        and tap["book_sha256"] == source["witness"]["book_sha256"]
        and tap["stream_sha256"] == data["sealed_stream_sha256"]
        and data["manifest_sha256"] == source["witness"]["manifest_sha256"]
        and source["coverage"]["receiver_ready_span_ns"] >= 180 * NS,
        "F3_SOURCE",
    )
    need(
        all(
            gateway[k] is True
            for k in (
                "publication_ledger_parity",
                "exact_http_version_parity",
                "eof_revocation_verified",
                "loopback_only",
            )
        )
        and set(gateway["products"]) == PRODUCTS,
        "F3_GATEWAY",
    )
    for row in gateway["products"].values():
        need(
            row["matched_states"] >= 120
            and row["observed_span_ns"] >= 170 * NS
            and all(
                row[k] is True
                for k in (
                    "post_eof_snapshot_503",
                    "post_eof_version_409",
                    "post_eof_cursor_409",
                    "resync_received",
                )
            ),
            "F3_PRODUCT",
        )


def f3_archive(raw):
    need(
        len(raw) <= MAX_ZIP and hashlib.sha256(raw).hexdigest() == F3_ZIP,
        "F3_ARTIFACT_PIN",
    )
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        need(z.namelist() == ["receipt.json"], "F3_ZIP_INVENTORY")
        need(z.getinfo("receipt.json").file_size <= MAX_ZIP, "F3_ZIP_BOUND")
        need(z.testzip() is None, "F3_ZIP_CRC")
        data = json.loads(z.read("receipt.json"))
    f3_identity(data)


def resources(samples, *, start, ready, end, raw_bytes, archive_bytes, child_gone):
    """Verify sample tuples (monotonic_ns, process-tree RSS, free disk)."""
    need(
        type(start) is int and type(ready) is int and type(end) is int,
        "DURATION_CLOCK_TYPE",
    )
    need(0 <= start <= ready <= end, "DURATION_CLOCK")
    need(DURATION * NS <= end - ready <= (DURATION + 25) * NS, "READY_DURATION")
    need(end - start <= (DURATION + 75) * NS, "PROCESS_DEADLINE")
    raw_cap, archive_cap = budgets(DURATION)
    exact_int(raw_bytes, 1, raw_cap, "RAW_CAP")
    exact_int(archive_bytes, 1, archive_cap, "ARCHIVE_CAP")
    need(child_gone is True, "CHILD_NOT_REAPED")
    need(2 <= len(samples) <= 12_000, "SAMPLE_BOUND")
    make_plan(samples[0][2])
    last = start
    for i, (now, rss, free) in enumerate(samples):
        exact_int(now, last + bool(i), min(end, last + NS), "SAMPLE_CLOCK_OR_GAP")
        exact_int(rss, 1, 3 * GIB, "RSS_BOUND")
        exact_int(free, DISK_RESERVE, 2**63 - 1, "DISK_RESERVE")
        last = now
    need(end - last <= NS, "FINAL_SAMPLE_GAP")
    return {
        "offline_policy_pass": True,
        "sample_count": len(samples),
        "live_30m_approved": False,
        "orders_enabled": False,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--f3-artifact", type=Path, required=True)
    p.add_argument("--disk-free-bytes", type=int, required=True)
    args = p.parse_args()
    try:
        with args.f3_artifact.open("rb") as stream:
            f3_archive(stream.read(MAX_ZIP + 1))
        print(json.dumps(make_plan(args.disk_free_bytes), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
        p.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
