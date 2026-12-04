import csv
import datetime as dt
import hashlib
import json
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

UTC = dt.UTC
windows = [("2025-10-01", "2025-10-08"), ("2025-10-08", "2025-10-15")]
products = ("BTC-USD", "ETH-USD")


def load(args):
    p, (start, end) = args
    lo, hi = (dt.datetime.fromisoformat(x).replace(tzinfo=UTC) for x in (start, end))
    query = urllib.parse.urlencode(
        {
            "start": lo.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end": hi.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "granularity": 3600,
        }
    )
    url = f"https://api.exchange.coinbase.com/products/{p}/candles?{query}"
    with urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "curl/8.0"}), timeout=25
    ) as response:
        raw = response.read(2_000_000)
    rows = sorted(
        (t, p, o, c)
        for t, _, _, o, c, _ in json.loads(raw)
        if lo.timestamp() <= t < hi.timestamp()
    )
    if [x[0] for x in rows] != list(
        range(int(lo.timestamp()), int(hi.timestamp()), 3600)
    ):
        raise ValueError("missing or duplicate real market candles")
    return (
        p,
        rows,
        {"url": url, "raw_sha256": hashlib.sha256(raw).hexdigest(), "rows": len(rows)},
    )


with ThreadPoolExecutor(max_workers=4) as pool:
    entries = list(pool.map(load, [(p, w) for p in products for w in windows]))
for p in products:
    with open(p + ".csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["ts", "product", "open", "close"])
        for name, rows, _ in entries:
            if name == p:
                writer.writerows(rows)
with open("source_receipts.json", "w") as f:
    json.dump([r[2] for r in entries], f, indent=2)
