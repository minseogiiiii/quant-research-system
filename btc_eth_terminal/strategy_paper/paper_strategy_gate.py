"""BTC/ETH spot strategy qualification and automated PAPER fills. No order transport."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sqlite3
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

PRODUCTS = {"BTC-USD", "ETH-USD"}
WINDOWS = (3, 6, 12)
POLICY = "momentum-p0-v1"
CAPITAL = 10_000.0
CAP_FRACTION = 0.10
STOP_DRAWDOWN = 0.02
MAX_ROWS = 200_000
MIN_BARS = 240
MIN_VALIDATION_ROUND_TRIPS = 4
HEADER = ["ts", "product", "open", "close"]


@dataclass(frozen=True)
class Bar:
    ts: int
    product: str
    open: float
    close: float


def stable(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(stable(value).encode()).hexdigest()


def read_bars(path, step):
    if not 1 <= step <= 86_400:
        raise ValueError("BAR_SECONDS_RANGE")
    bars = []
    with Path(path).open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != HEADER:
            raise ValueError("BAR_SCHEMA")
        for row in reader:
            if len(bars) >= MAX_ROWS or set(row) != set(HEADER):
                raise ValueError("BAR_LIMIT_OR_SCHEMA")
            b = Bar(
                int(row["ts"]), row["product"], float(row["open"]), float(row["close"])
            )
            if (
                b.ts <= 0
                or b.product not in PRODUCTS
                or not all(
                    math.isfinite(x) and 1e-8 <= x <= 1e9 for x in (b.open, b.close)
                )
            ):
                raise ValueError("INVALID_BAR")
            if bars and (b.product != bars[-1].product or b.ts != bars[-1].ts + step):
                raise ValueError("PRODUCT_CHANGE_OR_DUPLICATE_OR_GAP")
            bars.append(b)
    if not bars:
        raise ValueError("EMPTY_BARS")
    return bars


def fingerprint(bars):
    h = hashlib.sha256()
    for b in bars:
        h.update((stable(asdict(b)) + "\n").encode())
    return h.hexdigest()


def cost_rate(fee, spread, slip, stress=1):
    if (
        not all(math.isfinite(x) and 0 <= x <= 500 for x in (fee, spread, slip))
        or fee <= 0
    ):
        raise ValueError("INVALID_COST_ASSUMPTIONS")
    return (fee + spread / 2 + slip) * stress / 10_000


def position():
    return {
        "cash": CAPITAL,
        "units": 0.0,
        "peak": CAPITAL,
        "max_dd": 0.0,
        "halted": False,
        "open_ts": None,
        "trips": 0,
        "costs": 0.0,
    }


def liquidation_equity(s, price, rate):
    return s["cash"] + s["units"] * price * (1 - rate)


def update_risk(s, price, rate):
    equity = liquidation_equity(s, price, rate)
    s["peak"] = max(s["peak"], equity)
    s["max_dd"] = max(s["max_dd"], 1 - equity / s["peak"])
    s["halted"] |= s["max_dd"] >= STOP_DRAWDOWN
    return equity


def pulse(bars, i, window, s, rate, *, baseline=False, last=False):
    """Decision only uses bars closed before i. Orders fill at i's open."""
    b = bars[i]
    want = baseline or bars[i - 1].close > bars[i - 1 - window].close
    # The open can reveal a risk breach, never supply the signal.
    update_risk(s, b.open, rate)
    if s["halted"] or last:
        want = False
    fill = None
    if want and s["units"] == 0:
        budget = min(CAPITAL * CAP_FRACTION, s["cash"])
        if budget > 0:
            units = budget / (b.open * (1 + rate))
            s["units"] = units
            s["cash"] -= budget
            s["open_ts"] = b.ts
            fill = ("BUY", units, units * b.open * rate)
    elif not want and s["units"] > 0:
        units = s["units"]
        s["cash"] += units * b.open * (1 - rate)
        s["units"] = 0.0
        s["open_ts"] = None
        s["trips"] += 1
        fill = ("SELL", units, units * b.open * rate)
    if fill:
        s["costs"] += fill[2]
    equity = update_risk(s, b.close, rate)
    if fill:
        return {
            "ts": b.ts,
            "side": fill[0],
            "units": fill[1],
            "reference_open": b.open,
            "fees_spread_slippage": fill[2],
            "mode": "PAPER",
            "equity": equity,
        }
    return None


def simulate(bars, lo, hi, window, rate, *, baseline=False):
    s = position()
    for i in range(lo, hi):
        pulse(bars, i, window, s, rate, baseline=baseline, last=i == hi - 1)
    return {
        "net_return": s["cash"] / CAPITAL - 1,
        "max_drawdown": s["max_dd"],
        "round_trips": s["trips"],
        "halted": s["halted"],
        "cost": s["costs"],
    }


def qualify(bars, step, fee, spread, slip):
    if len(bars) < MIN_BARS:
        raise ValueError("INSUFFICIENT_BARS")
    n = len(bars)
    rate = cost_rate(fee, spread, slip)
    train_end, fold_end = n // 2, n * 3 // 4
    training = {
        w: simulate(bars, max(WINDOWS) + 1, train_end, w, rate * 2) for w in WINDOWS
    }
    eligible = [
        w
        for w in WINDOWS
        if not training[w]["halted"]
        and training[w]["round_trips"] >= MIN_VALIDATION_ROUND_TRIPS
    ]
    selected = max(
        eligible, key=lambda w: (training[w]["net_return"], -w), default=None
    )
    folds = []
    if selected is not None:
        for lo, hi in ((train_end, fold_end), (fold_end, n)):
            normal = simulate(bars, lo, hi, selected, rate)
            stressed = simulate(bars, lo, hi, selected, rate * 2)
            benchmark = simulate(bars, lo, hi, selected, rate * 2, baseline=True)
            folds.append(
                {
                    "from_ts": bars[lo].ts,
                    "thru_ts": bars[hi - 1].ts,
                    "normal": normal,
                    "double_cost": stressed,
                    "matched_budget_hold": benchmark,
                    "pass": (
                        not normal["halted"]
                        and not stressed["halted"]
                        and normal["net_return"] > 0
                        and stressed["net_return"] > max(0, benchmark["net_return"])
                        and stressed["round_trips"] >= MIN_VALIDATION_ROUND_TRIPS
                    ),
                }
            )
    verdict = (
        "PAPER_ELIGIBLE" if folds and all(f["pass"] for f in folds) else "REJECTED"
    )
    return {
        "policy": POLICY,
        "mode": "PAPER_ONLY",
        "verdict": verdict,
        "real_orders_enabled": False,
        "source": "CALLER_SUPPLIED_NOT_ATTESTED",
        "product": bars[0].product,
        "count": n,
        "dataset_sha256": fingerprint(bars),
        "through_ts": bars[-1].ts,
        "bar_seconds": step,
        "cost_bps": [fee, spread, slip],
        "window": selected,
        "train_end_ts": bars[train_end - 1].ts,
        "training_at_double_cost": {str(k): v for k, v in training.items()},
        "holdout_folds": folds,
    }


def paper(bars, report, db):
    n = report.get("count")
    if type(n) is not int or not MIN_BARS <= n <= len(bars):
        raise ValueError("QUALIFICATION_LENGTH")
    if report.get("verdict") != "PAPER_ELIGIBLE":
        raise ValueError("QUALIFICATION_REJECTED")
    fee, spread, slip = report["cost_bps"]
    rate = cost_rate(fee, spread, slip)
    expected = qualify(bars[:n], report["bar_seconds"], fee, spread, slip)
    if stable(expected) != stable(report):
        raise ValueError("QUALIFICATION_MISMATCH")
    rid = digest(expected)
    with sqlite3.connect(db, timeout=5) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS checkpoint ("
            "id INTEGER PRIMARY KEY CHECK(id=1), "
            "rid TEXT NOT NULL, count INTEGER NOT NULL, "
            "sha TEXT NOT NULL, state TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS fills ("
            "ts INTEGER PRIMARY KEY, body TEXT NOT NULL)"
        )
        conn.execute("BEGIN IMMEDIATE")
        old = conn.execute(
            "SELECT rid,count,sha,state FROM checkpoint WHERE id=1"
        ).fetchone()
        if old:
            saved_id, at, sha, raw = old
            if (
                saved_id != rid
                or not n <= at <= len(bars)
                or sha != fingerprint(bars[:at])
            ):
                raise ValueError("PAPER_HISTORY_CHANGED")
            s = json.loads(raw)
        else:
            at, s = n, position()
        fills = 0
        for i in range(at, len(bars)):
            fill = pulse(bars, i, report["window"], s, rate)
            if fill:
                conn.execute(
                    "INSERT INTO fills VALUES (?,?)", (fill["ts"], stable(fill))
                )
                fills += 1
        conn.execute(
            "INSERT OR REPLACE INTO checkpoint VALUES (1,?,?,?,?)",
            (rid, len(bars), fingerprint(bars), stable(s)),
        )
    return {
        "mode": "PAPER_ONLY",
        "real_orders_enabled": False,
        "qualification_sha256": rid,
        "appended_bars": len(bars) - at,
        "new_fills": fills,
        "through_ts": bars[-1].ts,
        "equity": liquidation_equity(s, bars[-1].close, rate),
        "risk_halted": s["halted"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    q = subs.add_parser("qualify")
    q.add_argument("csv")
    q.add_argument("--bar-seconds", type=int, required=True)
    for name in ("fee", "spread", "slip"):
        q.add_argument(f"--{name}-bps", type=float, required=True)
    p = subs.add_parser("paper")
    p.add_argument("csv")
    p.add_argument("report")
    p.add_argument("sqlite")
    p.add_argument("--watch-seconds", type=int, default=0)
    p.add_argument(
        "--stop-file", type=Path, help="Stop before reading new bars when file exists"
    )
    a = parser.parse_args()
    try:
        if a.action == "qualify":
            bars = read_bars(a.csv, a.bar_seconds)
            report = qualify(bars, a.bar_seconds, a.fee_bps, a.spread_bps, a.slip_bps)
            print(stable(report))
            return 0 if report["verdict"] == "PAPER_ELIGIBLE" else 2
        if a.watch_seconds and not 1 <= a.watch_seconds <= 3600:
            raise ValueError("WATCH_INTERVAL_RANGE")
        report = json.loads(Path(a.report).read_text(encoding="utf-8"))
        seen = None
        while True:
            if a.stop_file and a.stop_file.exists():
                print(
                    stable(
                        {
                            "mode": "PAPER_ONLY",
                            "status": "MANUAL_STOP",
                            "real_orders_enabled": False,
                        }
                    ),
                    flush=True,
                )
                return 0
            stat = Path(a.csv).stat()
            version = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
            if a.watch_seconds and version == seen:
                time.sleep(a.watch_seconds)
                continue
            bars = read_bars(a.csv, report["bar_seconds"])
            if a.watch_seconds and bars[-1].ts + report["bar_seconds"] > time.time():
                raise ValueError("BAR_NOT_CLOSED")
            result = paper(bars, report, a.sqlite)
            seen = version
            if result["appended_bars"] or not a.watch_seconds:
                print(stable(result), flush=True)
            if not a.watch_seconds:
                return 0
            time.sleep(a.watch_seconds)
    except (ValueError, TypeError, OSError, KeyError, sqlite3.Error) as exc:
        print(
            stable({"error": str(exc), "real_orders_enabled": False}), file=sys.stderr
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
