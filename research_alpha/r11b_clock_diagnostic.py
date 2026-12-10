"""Source-only diagnostic of blocked R11B days. No price returns or strategy."""
import csv
import gzip
import hashlib
import io
import json
import pathlib
from r11bc_preflight import BASE,download,check

DAYS=("2024-03-01","2024-06-01","2024-08-01","2024-12-01")
results=[]
for day in DAYS:
    url=f"{BASE}/derivative_ticker/{day.replace('-','/')}/BTCUSDT.csv.gz"
    item={"day":day,"status":"BLOCKED"}
    try:
        raw=download(url)
        item.update(sha256=hashlib.sha256(raw).hexdigest(),**check(day,"derivative_ticker",raw))
        prev=None; prev_oi=None; skew=[]; conflicts=ties=0; changes_on_skew=0
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
            for row in csv.DictReader(io.TextIOWrapper(gz,encoding="utf-8-sig")):
                t,e=int(row["local_timestamp"]),int(row["timestamp"])
                oi=row["open_interest"]
                if prev==t:
                    ties+=1
                    conflicts+=oi!=prev_oi
                if e>t:
                    skew.append(e-t)
                    changes_on_skew+=bool(oi and prev_oi and oi!=prev_oi)
                prev,prev_oi=t,oi
        item.update(max_positive_event_clock_skew_us=max(skew,default=0),ties=ties,
                    adjacent_tied_oi_conflicts=conflicts,oi_changes_on_positive_skew_rows=changes_on_skew,
                    status="DIAGNOSED")
    except Exception as exc:
        item["error"]=f"{type(exc).__name__}: {exc}"
    results.append(item)
report={"scope":"source-only diagnostic; original R11B result remains inconclusive; no revised eligibility or outcomes",
        "results":results}
pathlib.Path("r11b_clock_diagnostic.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
raise SystemExit(0 if all(x["status"]=="DIAGNOSED" for x in results) else 1)
