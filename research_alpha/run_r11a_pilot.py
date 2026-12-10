"""Frozen R11A exploratory matched-control mechanism pilot; no trading."""
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import math
import pathlib
import random
import statistics as st
import zipfile
from collections import defaultdict

from preflight import BASE, TARDIS, SYMBOL, fetch, day_bounds, verify_csv

HERE = pathlib.Path(__file__).resolve().parent
PROTOCOL = HERE / "r11a_pilot_protocol.json"
OUT = pathlib.Path("r11a_pilot.json")


def inputs(day):
    kurl = f"{BASE}/futures/um/daily/klines/{SYMBOL}/1m/{SYMBOL}-1m-{day}.zip"
    lurl = f"{TARDIS}/{day.replace('-', '/')}/{SYMBOL}.csv.gz"
    k, l = fetch(kurl), fetch(lurl)
    kh, lh = (hashlib.sha256(x).hexdigest() for x in (k, l))
    if fetch(kurl + ".CHECKSUM", 4096).decode().split()[0].lower() != kh:
        raise ValueError("publisher checksum mismatch")
    verify_csv(k, "perp", day)
    verify_csv(l, "liquidations", day)
    with zipfile.ZipFile(io.BytesIO(k)) as z:
        name = [n for n in z.namelist() if n.endswith(".csv")][0]
        rows = list(csv.reader(io.StringIO(z.read(name).decode("utf-8-sig"))))
    if rows[0][0] in ("open_time", "Open time"):
        rows = rows[1:]
    op = [float(x[1]) for x in rows]
    cl = [float(x[4]) for x in rows]
    vol = [float(x[5]) for x in rows]
    buy = [float(x[9]) for x in rows]
    start, _ = day_bounds(day)
    sells = [0.0] * 1440
    with gzip.GzipFile(fileobj=io.BytesIO(l)) as f:
        for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
            minute = (int(row["local_timestamp"]) // 10**6 - start) // 60
            if row["side"] == "sell":
                sells[minute] += float(row["price"]) * float(row["amount"])
    return op, cl, vol, buy, sells, kh, lh


def candidates(op, cl, vol, buy, sells):
    treated, controls = [], []
    for t in range(60, 1419):
        ret = cl[t] / op[t - 4] - 1
        v = sum(vol[t - 4:t + 1])
        if v <= 0:
            continue
        imbalance = 1 - 2 * sum(buy[t - 4:t + 1]) / v
        prior = sum(sells[t - 4:t])
        if ret > -0.0015 or imbalance < 0.15 or prior < 50000:
            continue
        # No target is used in selection or matching.
        record = (t, ret, imbalance, math.log(prior))
        (treated if sells[t] <= 0.25 * prior / 4 else controls).append(record)
    return treated, controls


def pair_indices(treated, controls):
    used = []
    pairs = []
    for a in treated:
        if any(abs(a[0] - t) < 25 for t in used):
            continue
        choices = []
        for c in controls:
            if abs(c[0] - a[0]) < 25 or any(abs(c[0] - t) < 25 for t in used):
                continue
            dr, dv, dl = [abs(x-y) for x,y in zip(a[1:], c[1:])]
            if dr > 0.0015 or dv > 0.2 or dl > math.log(4):
                continue
            distance = dr / 0.0015 + dv / 0.2 + dl / math.log(4)
            choices.append((distance, c[0]))
        if not choices:
            continue
        _, control = min(choices)
        used.extend([a[0], control])
        pairs.append((a[0], control))
    return pairs


def percentile(values, p):
    return sorted(values)[int((len(values)-1)*p)]


def main():
    by_day = defaultdict(list)
    provenance = []
    counts = dict(treatment_candidates=0, control_candidates=0)
    blocked = []
    for month in range(1, 13):
        day = f"2024-{month:02d}-01"
        try:
            op, cl, vol, buy, sells, kh, lh = inputs(day)
            a, c = candidates(op, cl, vol, buy, sells)
            pairs = pair_indices(a, c)
            counts["treatment_candidates"] += len(a)
            counts["control_candidates"] += len(c)
            for t, u in pairs:
                # Bar t is observable at the next minute; entry at t+2.
                by_day[day].append((op[t+17]/op[t+2]-1, op[u+17]/op[u+2]-1))
            provenance.append(dict(day=day, perp_sha256=kh, liquidation_sha256=lh))
        except Exception as exc:
            blocked.append(dict(day=day, error=f"{type(exc).__name__}: {exc}"))
    groups = list(by_day.values())
    pairs = [p for g in groups for p in g]
    result = dict(scope="exploratory matched-control pilot; not holdout or execution",
                  protocol_sha256=hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
                  code_sha256=hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),
                  validated_days=len(provenance), blocked=blocked, provenance=provenance,
                  paired_days=len(groups), pairs=len(pairs), **counts,
                  decision="INCONCLUSIVE", alpha_status="NO_CONFIRMED_EXECUTABLE_ALPHA")
    if pairs:
        a = st.mean(x for x,y in pairs)
        c = st.mean(y for x,y in pairs)
        diff = st.mean(x-y for x,y in pairs)
        rng = random.Random(1101)
        boot = []
        for _ in range(2000):
            sample = [p for _ in groups for p in rng.choice(groups)]
            boot.append(st.mean(x-y for x,y in sample))
        ci = [percentile(boot, .025), percentile(boot, .975)]
        result.update(mean_treated_bps=a*10000, mean_control_bps=c*10000,
                      paired_difference_bps=diff*10000, cluster_ci95_bps=[x*10000 for x in ci],
                      hypothetical_cost_haircut_bps={str(k):a*10000-k for k in (10,25,50)})
        if not blocked and len(pairs)>=20 and len(groups)>=8:
            result["decision"] = ("EXPLORATORY_MECHANISM_SUPPORT"
                                  if ci[0]>0 and diff>0 and a>0
                                  else "MECHANISM_NOT_SUPPORTED")
    OUT.write_text(json.dumps(result, indent=2)+"\n")
    print(json.dumps(result, indent=2))
    return 1 if blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())
