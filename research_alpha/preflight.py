"""Bounded historical schema preflight. No strategy or protected holdout."""
import csv
from collections import Counter
import datetime as dt
import gzip
import hashlib
import io
import json
import math
import pathlib
import urllib.request
import zipfile

DAYS = ("2024-01-01", "2024-07-01")
SYMBOL = "BTCUSDT"
MAX_BYTES = 24 * 1024 * 1024
BASE = "https://data.binance.vision/data"
TARDIS = "https://datasets.tardis.dev/v1/binance-futures/liquidations"
OUT = pathlib.Path("r11_preflight.json")


def fetch(url, limit=MAX_BYTES):
    request = urllib.request.Request(url, headers={"User-Agent": "R11-research-preflight/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("compressed byte cap exceeded")
    return data


def day_bounds(day):
    start = dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc)
    return int(start.timestamp()), int(start.timestamp()) + 86400


def positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError("expected finite positive value")
    return number


def verify_csv(data, kind, day):
    if kind == "liquidations":
        raw = gzip.decompress(data)
    else:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [n for n in archive.infolist() if n.filename.endswith(".csv")]
            if len(names) != 1 or names[0].file_size > 128 * 1024 * 1024:
                raise ValueError("unexpected archive content")
            raw = archive.read(names[0])
    if len(raw) > 128 * 1024 * 1024:
        raise ValueError("uncompressed byte cap exceeded")
    start, end = day_bounds(day)
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig")))
    first = next(reader)
    count = 0
    times = []
    original_times = []
    exchange_reversals = 0
    exact_repeats = 0
    last_row = None
    last_event = None
    negative_latency = 0
    missing_ids = 0
    if kind == "liquidations":
        expected = ["exchange", "symbol", "timestamp", "local_timestamp", "id", "side", "price", "amount"]
        if first != expected:
            raise ValueError("unexpected liquidation schema: " + str(first))
        for row in reader:
            if len(row) != 8 or row[0] != "binance-futures" or row[1] != SYMBOL:
                raise ValueError("liquidation identity/schema mismatch")
            event, arrival = int(row[2]), int(row[3])
            if not start * 10**6 <= arrival < end * 10**6:
                raise ValueError("arrival outside requested date")
            if row[5] not in ("buy", "sell", "unknown"):
                raise ValueError("invalid side")
            positive(row[6])
            positive(row[7])
            exchange_reversals += last_event is not None and event < last_event
            negative_latency += arrival < event
            missing_ids += not row[4]
            exact_repeats += row == last_row
            last_event, last_row = event, row
            times.append(arrival)
            count += 1
        if not count:
            raise ValueError("no events; distinguish zero events from missing feed")
    elif kind == "metrics":
        if not {"create_time", "symbol", "sum_open_interest"}.issubset(first):
            raise ValueError("unexpected metrics schema: " + str(first))
        for row in reader:
            record = dict(zip(first, row, strict=True))
            if record["symbol"] != SYMBOL:
                raise ValueError("metrics symbol mismatch")
            original_times.append(record["create_time"])
            timestamp = dt.datetime.fromisoformat(record["create_time"]).replace(tzinfo=dt.timezone.utc)
            t = int(timestamp.timestamp())
            # Archive boundary may include next midnight, recorded rather than silently dropped.
            if not start <= t <= end:
                raise ValueError("metrics time outside requested date")
            positive(record["sum_open_interest"])
            times.append(t)
            count += 1
    else:
        rows = reader if first[0] in ("open_time", "Open time") else __import__("itertools").chain([first], reader)
        for row in rows:
            if len(row) != 12:
                raise ValueError("unexpected kline schema")
            t = int(row[0])
            if not start * 1000 <= t < end * 1000 or t % 60000:
                raise ValueError("kline timestamp/unit mismatch")
            o, h, l, c = map(positive, row[1:5])
            if not l <= min(o, c) <= max(o, c) <= h:
                raise ValueError("invalid OHLC")
            if int(row[6]) != t + 59999:
                raise ValueError("close time mismatch")
            volume, buy = float(row[5]), float(row[9])
            if not math.isfinite(volume) or not math.isfinite(buy) or not 0 <= buy <= volume:
                raise ValueError("invalid volume")
            times.append(t)
            count += 1
    if not count:
        raise ValueError("empty dataset")
    descending = sum(b < a for a, b in zip(times, times[1:]))
    duplicate_times = len(times) - len(set(times))
    source_descending = descending
    if kind == "metrics":
        # Historical archive row order is not a receipt timestamp. Never impute.
        # A complete, unique, exact UTC grid is required before canonical sorting.
        if sorted(times) != list(range(start, end, 300)):
            raise ValueError("incomplete or duplicate OI UTC grid")
        times = sorted(times)
        descending = 0
    gaps = None
    if kind != "liquidations":
        step = 300 if kind == "metrics" else 60000
        gaps = sum(b - a != step for a, b in zip(times, times[1:]))
        expected = (288, 289) if kind == "metrics" else (1440,)
        if count not in expected or gaps or descending or duplicate_times:
            diagnostic = dict(rows=count, gaps=gaps, duplicates=duplicate_times,
                              descending=descending,
                              interval_histogram=dict(Counter(b-a for a,b in zip(times,times[1:])).most_common(20)),
                              first_raw_times=original_times[:12],
                              last_raw_times=original_times[-12:],
                              phase_histogram=dict(Counter(t % step for t in times).most_common(20)),
                              first_timestamp=times[0], last_timestamp=times[-1])
            raise ValueError("unexpected grid: " + json.dumps(diagnostic, sort_keys=True))
    elif descending:
        raise ValueError("arrival order reversed")
    return dict(rows=count, first_timestamp=times[0], last_timestamp=times[-1],
                duplicate_timestamps=duplicate_times, nonstandard_intervals=gaps,
                source_descending_intervals=source_descending,
                exchange_timestamp_reversals=exchange_reversals,
                negative_latency_rows=negative_latency, adjacent_exact_repeats=exact_repeats,
                missing_liquidation_ids=missing_ids,
                raw_csv_sha256=hashlib.sha256(raw).hexdigest())


def sources(day):
    for name, prefix, folder in (
        ("perp", "futures/um/daily", "klines"),
        ("spot", "spot/daily", "klines"),
        ("metrics", "futures/um/daily", "metrics"),
    ):
        if folder == "klines":
            url = f"{BASE}/{prefix}/klines/{SYMBOL}/1m/{SYMBOL}-1m-{day}.zip"
        else:
            url = f"{BASE}/{prefix}/metrics/{SYMBOL}/{SYMBOL}-metrics-{day}.zip"
        yield name, url
    yield "liquidations", f"{TARDIS}/{day.replace('-', '/')}/{SYMBOL}.csv.gz"


def main():
    results = []
    for day in DAYS:
        for kind, url in sources(day):
            item = dict(date=day, kind=kind, url=url, status="BLOCKED")
            try:
                data = fetch(url)
                item.update(bytes=len(data), archive_sha256=hashlib.sha256(data).hexdigest())
                if kind != "liquidations":
                    expected = fetch(url + ".CHECKSUM", 4096).decode().split()[0].lower()
                    if expected != item["archive_sha256"]:
                        raise ValueError("publisher SHA256 mismatch")
                    item["publisher_checksum_verified"] = True
                item.update(verify_csv(data, kind, day))
                item["status"] = "SCHEMA_PASS"
            except Exception as exc:
                item["error"] = f"{type(exc).__name__}: {exc}"
            results.append(item)
    report = dict(scope="exploratory schema only, no returns or holdout",
                  all_schema_pass=all(x["status"] == "SCHEMA_PASS" for x in results),
                  limitations=["Binance liquidation snapshots are censored; not complete liquidation volume",
                               "Archive timestamps are not proof of historical receipt for Binance bars and metrics",
                               "Tardis arrival reflects vendor capture, not our execution latency",
                               "No quotes, actual fills, license or cross-venue execution verified"],
                  results=results, alpha_status="NO_CONFIRMED_EXECUTABLE_ALPHA")
    OUT.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0 if report["all_schema_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
