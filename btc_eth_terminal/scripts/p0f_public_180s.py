"""Bounded read-only P0-F public preflight; permanently quarantined archive."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

from independent_soak_replay import parse_utc, strict_json
from p0e4_quarantine_audit import verify
from p0f4_clock_bridge import FixtureClock, verify_span
from p0f4_process_guard import ProcessGuard
from q293_long_policy import DISK_RESERVE, GIB, budgets, process_sample

ROOT = Path(__file__).resolve().parents[1]
COLLECTOR = ROOT / "scripts/p0e_quarantine_collector.mjs"
MOCK = ROOT / "tests/q292_dual_source_mock.mjs"
PRODUCTS = {"BTC-USD", "ETH-USD"}
DURATION = 180
F4_SEGMENTED_FIXTURE_DURATION = 35


class PreflightRejected(ValueError):
    pass


def need(ok, reason):
    if not ok:
        raise PreflightRejected("P0F_" + reason)


def coverage(root, m, duration, *, fixture_clock=None):
    snapshots = set()
    ready_ns = last_ns = None
    hb = []
    counters = []
    updates = dict.fromkeys(PRODUCTS, 0)
    trades = dict.fromkeys(PRODUCTS, 0)
    ready_utc = None
    ledger = None
    if fixture_clock is not None:
        # F2 reuses capture from this module. Only the completed offline
        # reader imports the common capacity gate, after both modules load.
        from p0f4_capacity import SourceLedger

        ledger = SourceLedger(duration)
    line_limit = 18_000_000 if ledger is None else ledger.limits["encoded_line_bytes"]
    for ch in m["chunks"]:
        chunk_bytes = 0
        with (root / ch["file"]).open("rb") as stream:
            while line := stream.readline(line_limit + 1):
                need(len(line) <= line_limit, "LINE_LIMIT")
                env = strict_json(line)
                if ledger is not None:
                    ledger.accept(len(env["raw_text"].encode("utf-8")), len(line))
                    chunk_bytes += len(line)
                wire = strict_json(env["raw_text"])
                mono = int(env["local_monotonic_ns"])
                need(last_ns is None or mono > last_ns, "CLOCK")
                last_ns = mono
                channel = wire["channel"]
                if channel == "l2_data":
                    for ev in wire["events"]:
                        p = ev["product_id"]
                        if ev["type"] == "snapshot":
                            snapshots.add(p)
                        elif ready_ns is not None:
                            updates[p] += 1
                    if ready_ns is None and snapshots == PRODUCTS:
                        ready_ns = mono
                        ready_utc = env["received_utc"]
                elif channel == "heartbeats":
                    ev = wire["events"]
                    need(len(ev) == 1, "HEARTBEAT_SCHEMA")
                    v = ev[0]["heartbeat_counter"]
                    need(
                        type(v) is int
                        or type(v) is str and v.isascii() and v.isdecimal()
                        and len(v) <= 16,
                        "HEARTBEAT_COUNTER",
                    )
                    counter = int(v)
                    need(
                        0 <= counter < 2**53
                        and (not counters or counter == counters[-1] + 1),
                        "HEARTBEAT_COUNTER",
                    )
                    counters.append(counter)
                    hb.append(mono)
                elif channel == "market_trades" and ready_ns is not None:
                    for ev in wire["events"]:
                        if ev["type"] == "update":
                            for tr in ev["trades"]:
                                trades[tr["product_id"]] += 1
        if ledger is not None:
            need(chunk_bytes == ch["archived_line_bytes"], "F4_SEAL_BYTES")
    need(
        ready_ns is not None and last_ns is not None
        and ready_utc == m["capture_window_start_ready_utc"],
        "READY_CLOCK",
    )
    span = last_ns - ready_ns
    need(duration * 10**9 <= span <= (duration + 20) * 10**9, "RECEIVER_SPAN")
    during = [t for t in hb if t >= ready_ns]
    need(len(during) >= (duration * 85 + 99) // 100, "HEARTBEAT_COVERAGE")
    gaps = [b - a for a, b in zip(during[:-1], during[1:], strict=True)]
    need(
        during[0] - ready_ns <= 9 * 10**9
        and last_ns - during[-1] <= 4_500_000_000
        and all(0 < g <= 4_500_000_000 for g in gaps),
        "HEARTBEAT_STALE",
    )
    need(all(x > 0 for x in updates.values()), "BOTH_BOOKS_UPDATED")
    result = {
        "receiver_ready_span_ns": span,
        "heartbeats_after_ready": len(during),
        "max_heartbeat_gap_ns": max(gaps, default=0),
        "first_heartbeat_after_ready_ns": during[0] - ready_ns,
        "last_heartbeat_to_end_ns": last_ns - during[-1],
        "book_updates_after_ready": updates,
        "trade_records_after_ready": trades,
    }
    if ledger is not None:
        totals = ledger.seal()
        need(totals["messages"] == m["messages"], "F4_SEAL_MESSAGES")
        result["fixture_time_and_bytes"] = {
            **verify_span(fixture_clock, ready_ns, last_ns),
            "sealed_wire_bytes": totals["raw_frame_bytes"],
            "sealed_archive_line_bytes": totals["encoded_line_bytes"],
            "sealed_messages": totals["messages"],
        }
    return result


def assess(root, pin, *, fixture=False, duration=DURATION, fixture_clock=None):
    need(fixture_clock is None or fixture is True, "F4_FIXTURE_ONLY")
    need(
        (fixture and (
            duration == 15 or (
                duration == F4_SEGMENTED_FIXTURE_DURATION and fixture_clock is not None
            )
        )) or (not fixture and duration == DURATION),
        "DURATION_POLICY",
    )
    witness = verify(root, pin, fixture=fixture)
    raw = (root / "manifest.json").read_bytes()
    need(hashlib.sha256(raw).hexdigest() == pin, "MANIFEST_CHANGED")
    m = strict_json(raw)
    need(
        m["finish_reason"] == "DURATION_REACHED"
        and m["required_duration_seconds"] == duration
        and m["faults"] == [] and len(m["connections"]) == 1
        and m["total_reconnects"] == 0
        and m["complete_sequence_per_connection"] is True
        and m["all_connections_have_snapshots"] is True
        and m["connections"][0]["integrity_fault"] is False,
        "CLEAN_DIAGNOSTIC_WINDOW",
    )
    need(
        (parse_utc(m["finished_at_utc"])
         - parse_utc(m["capture_window_start_ready_utc"])).total_seconds()
        <= duration + 25,
        "WALL_WINDOW",
    )
    cov = coverage(root, m, duration, fixture_clock=fixture_clock)
    need(
        fixture or all(x > 0 for x in cov["trade_records_after_ready"].values()),
        "BOTH_TRADE_STREAMS",
    )
    need(hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest() == pin,
         "MANIFEST_CHANGED")
    return {
        "witness": witness, "coverage": cov,
        "single_connection_window_verified": True,
        "actual_live_observer_parity_verified": False,
        "research_admitted": False,
        "market_authentication_verified": False,
        "five_hour_approved": False,
        "orders_enabled": False,
    }


def capture(
    work, *, fixture=False, observer=None, f4_fixture_guard=False,
    f4_segmented_fixture=False,
):
    """Private scratch only; no caller-controlled public endpoint or duration."""
    need(not f4_fixture_guard or fixture is True, "F4_FIXTURE_ONLY")
    need(
        type(f4_segmented_fixture) is bool
        and (
            not f4_segmented_fixture or (fixture is True and f4_fixture_guard is True)
        ),
        "F4_SEGMENTED_FIXTURE_ONLY",
    )
    work = Path(work)
    need(work.is_absolute() and not work.exists() and work.parent.is_dir(), "WORK")
    need(not any(p.is_symlink() for p in work.parents), "WORK_PATH")
    duration = 15 if fixture else DURATION
    if f4_segmented_fixture:
        duration = F4_SEGMENTED_FIXTURE_DURATION
    raw_cap, archive_cap = budgets(duration)
    need(shutil.disk_usage(work.parent).free >= DISK_RESERVE + archive_cap + GIB,
         "DISK_PREFLIGHT")
    work.mkdir(mode=0o700)
    env = {
        "PATH": os.environ["PATH"],
        "SOAK_TEST_FIXTURE": "1" if fixture else "0",
        "P0E_QUARANTINE_CANDIDATE": "1",
        "SOAK_DURATION_SECONDS": str(duration),
        "SOAK_RAW_BUDGET_BYTES": str(raw_cap),
        "SOAK_ARCHIVE_BUDGET_BYTES": str(archive_cap),
        "SOAK_DISK_RESERVE_BYTES": str(DISK_RESERVE),
        "SOAK_CHUNK_LIMIT_BYTES": "8000000",
        "SOAK_TEST_DISCONNECT_AFTER_MESSAGES": "0",
    }
    if observer is not None:
        env["V36_LIVE_TAP_SOCKET"] = str(observer.prepare(work))
    command = ["node"]
    if fixture:
        env["V36_TAP_FIXTURE_MODE"] = "1"
        command.extend(["--import", str(MOCK)])
    else:
        env["P0E_REAL_PREFLIGHT"] = "1"
    if f4_fixture_guard:
        env["P0F4_QUALIFICATION_MODE"] = "fixture-v1"
        command.extend(["--import", str(ROOT / "tests/p0f4_fixture_clock.mjs")])
    command.append(str(COLLECTOR))
    start_ns = time.monotonic_ns()
    clock = FixtureClock(work, start_ns) if f4_fixture_guard else None
    clock_receipt = producer_clock = None
    start = last = time.monotonic()
    guard = None
    peak = samples = 0
    max_gap = 0.0
    with (work / "private-process.log").open("xb") as log:
        child = subprocess.Popen(
            command, cwd=work, env=env, stdout=log, stderr=log,
            start_new_session=True,
        )
        try:
            if f4_fixture_guard:
                guard = ProcessGuard(
                    child, work, started_ns=start_ns,
                    deadline_ns=start_ns + (duration + 75) * 10**9,
                )
            if observer is not None:
                observer.start(child.pid)
            while child.poll() is None:
                now = time.monotonic()
                max_gap = max(max_gap, now - last)
                last = now
                need(now - start <= duration + 75, "PROCESS_DEADLINE")
                if guard is None:
                    rss = process_sample(os.getpid())["rss_bytes"]
                    need(shutil.disk_usage(work).free >= DISK_RESERVE, "DISK_RESERVE")
                else:
                    clock.poll()
                    guard.tick()
                    if observer is not None:
                        observer.checkpoint()
                    rss = guard.samples[-1][1]
                peak = max(peak, rss)
                samples += 1
                need(peak <= 3 * GIB and max_gap <= 1, "RESOURCE_BOUND")
                need(log.tell() <= 128 * 1024, "LOG_BOUND")
                time.sleep(.25)
            need(child.returncode == 2, "COLLECTOR_EXIT")
            if guard is not None:
                exit_observed_ns = time.monotonic_ns()
                clock.poll()
                clock_receipt = clock.seal(exit_observed_ns)
                need(
                    guard.samples
                    and exit_observed_ns - guard.samples[-1][0] <= 10**9,
                    "F4_FINAL_SAMPLE_GAP",
                )
            if observer is not None:
                observer.finish()
                if guard is not None:
                    producer_clock = observer.verify_producer_clock(
                        clock_receipt, duration,
                    )
        finally:
            if guard is not None:
                guard.close()
            elif child.poll() is None:
                os.killpg(child.pid, signal.SIGTERM)
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait(timeout=5)
    roots = list((work / "soak_evidence").glob("coinbase_btc_eth_soak_*"))
    need(len(roots) == 1, "ARCHIVE_INVENTORY")
    root = roots[0]
    path = root / "manifest.json"
    need(path.is_file() and not path.is_symlink()
         and 0 < path.stat().st_size <= 1_000_000, "MANIFEST_BOUND")
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    return root, pin, {
        "sample_count": samples, "peak_sampled_tree_rss_bytes": peak,
        "max_monitor_gap_seconds": max_gap,
        "process_elapsed_seconds": time.monotonic() - start,
        **(
            {"fixture_process_witness": guard.summary(), "fixture_clock": clock_receipt,
             "fixture_producer_clock": producer_clock}
            if guard is not None else {}
        ),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--execute-public-180s", action="store_true", required=True)
    p.add_argument("--workdir", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    receipt = {
        "schema": "p0f_public_180s_v1",
        "source_sha": os.environ["GITHUB_SHA"],
        "run_id": int(os.environ["GITHUB_RUN_ID"]),
        "status": "FAIL", "synthetic": False, "requested_duration_seconds": DURATION,
        "raw_archive_uploaded": False, "ephemeral_ci_storage": True,
        "production_collector_promoted": False, "research_admitted": False,
        "actual_live_observer_parity_verified": False,
        "market_authentication_verified": False, "zero_gap_certified": False,
        "thirty_minute_approved": False, "five_hour_approved": False,
        "orders_enabled": False,
    }
    try:
        root, pin, resources = capture(a.workdir)
        receipt.update(resources=resources, manifest_sha256=pin)
        receipt.update(assess(root, pin))
        receipt["status"] = "PASS"
    except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
        receipt["failure"] = (
            str(exc) if isinstance(exc, PreflightRejected) else type(exc).__name__
        )
    a.output.write_text(json.dumps(receipt, sort_keys=True, allow_nan=False) + "\n")
    print("P0F_" + receipt["status"], receipt.get("failure", ""), flush=True)
    return 0 if receipt["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
