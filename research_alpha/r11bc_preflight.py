"""Historical-only PIT and book preflight. Never reads 2025+ data."""
import csv
import gzip
import hashlib
import io
import json
import math
import pathlib
import statistics
import urllib.request
from collections import Counter
from preflight import day_bounds

DAYS=("2024-01-01","2024-07-01")
BASE="https://datasets.tardis.dev/v1/binance-futures"
CAP=128*1024*1024
ROW_CAP=5_000_000

def download(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"R11 historical research"}),timeout=45) as resp:
        data=resp.read(CAP+1)
    if len(data)>CAP:
        raise ValueError("compressed cap exceeded")
    return data

def quantile(a,q):
    a=sorted(a)
    return a[int((len(a)-1)*q)] if a else None

def check(day,kind,data):
    start,end=day_bounds(day)
    start*=1_000_000; end*=1_000_000
    n=missing=changed=negative=ties=0
    last_ts=None; first_ts=None; last_oi=None; last_change=None
    gaps=[]; change_gaps=[]; spreads=[]; depth=[]; minutes=set()
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
        rows=csv.DictReader(io.TextIOWrapper(gz,encoding="utf-8-sig"))
        required={"exchange","symbol","timestamp","local_timestamp"}
        required |= {"open_interest"} if kind=="derivative_ticker" else {"ask_price","bid_price","ask_amount","bid_amount"}
        if not required.issubset(rows.fieldnames or []):
            raise ValueError("missing fields: "+str(rows.fieldnames))
        for row in rows:
            n+=1
            if n>ROW_CAP:
                raise ValueError("row cap exceeded")
            if row["exchange"]!="binance-futures" or row["symbol"]!="BTCUSDT":
                raise ValueError("identity mismatch")
            t=int(row["local_timestamp"]); e=int(row["timestamp"])
            if not start<=t<end or (last_ts is not None and t<last_ts):
                raise ValueError("arrival ordering/range")
            if first_ts is None: first_ts=t
            if last_ts is not None:
                gaps.append((t-last_ts)/1e6); ties+=t==last_ts
            last_ts=t
            negative+=e>t
            if kind=="derivative_ticker":
                v=row["open_interest"]
                if not v:
                    missing+=1; continue
                v=float(v)
                if not math.isfinite(v) or v<=0: raise ValueError("invalid OI")
                if last_oi is None or v!=last_oi:
                    changed+=1
                    if last_change is not None: change_gaps.append((t-last_change)/1e6)
                    last_change=t
                last_oi=v
            else:
                if any(not row[k] for k in ("ask_price","bid_price","ask_amount","bid_amount")):
                    missing+=1; continue
                a,b,aq,bq=(float(row[k]) for k in ("ask_price","bid_price","ask_amount","bid_amount"))
                if not all(math.isfinite(v) and v>0 for v in (a,b,aq,bq)) or a<=b:
                    raise ValueError("invalid/crossed quote")
                spreads.append(2e4*(a-b)/(a+b)); depth.append(b*bq)
            minutes.add((t-start)//60_000_000)
    if n==0 or len(minutes)<1400 or (kind=="derivative_ticker" and changed<100):
        raise ValueError("coverage gate")
    return dict(rows=n,missing_required_values=missing,arrival_minutes=len(minutes),
                first_arrival_us=first_ts,last_arrival_us=last_ts,arrival_ties=ties,
                event_after_arrival=negative,arrival_gap_p99_sec=quantile(gaps,.99),
                arrival_gap_max_sec=max(gaps,default=None),oi_value_changes=changed if kind=="derivative_ticker" else None,
                oi_change_gap_p50_sec=quantile(change_gaps,.5),oi_change_gap_p99_sec=quantile(change_gaps,.99),
                oi_change_gap_max_sec=max(change_gaps,default=None),spread_median_bps=quantile(spreads,.5),
                spread_p99_bps=quantile(spreads,.99),best_bid_notional_median=quantile(depth,.5),
                best_bid_notional_p10=quantile(depth,.1))

def main():
    results=[]
    for day in DAYS:
        for kind in ("derivative_ticker","quotes"):
            url=f"{BASE}/{kind}/{day.replace('-','/')}/BTCUSDT.csv.gz"
            result=dict(day=day,kind=kind,url=url,status="BLOCKED")
            try:
                raw=download(url)
                result.update(sha256=hashlib.sha256(raw).hexdigest(),compressed_bytes=len(raw))
                result.update(check(day,kind,raw))
                result["status"]="SCHEMA_PASS"
            except Exception as exc:
                result["error"]=f"{type(exc).__name__}: {exc}"
            results.append(result)
    report=dict(scope="historical two-day source audit; no forward outcomes or execution",
                results=results,all_pass=all(x["status"]=="SCHEMA_PASS" for x in results),
                limitations=["vendor receipt not our receipt","OI change is observable, not a fresh measurement guarantee",
                "quotes are reconstructed BBO, not full depth or executable fills","archive completeness not proved by minute coverage",
                "no 2025+ data or raw redistribution"],alpha_status="NO_CONFIRMED_EXECUTABLE_ALPHA")
    pathlib.Path("r11bc_preflight.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
    return 0 if report["all_pass"] else 1
if __name__=="__main__":
    raise SystemExit(main())
