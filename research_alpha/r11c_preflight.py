"""R11C: historical top-5 and taker trade source audit; no outcome analysis."""
import csv,gzip,hashlib,io,json,math,pathlib,statistics,urllib.request
from collections import Counter
from preflight import day_bounds
BASE="https://datasets.tardis.dev/v1/binance-futures"
DAYS=("2024-01-01","2024-07-01")
CAP=384*1024*1024
ROW_CAP=8_000_000
US=1_000_000

def download(day,kind):
    if not day.startswith("2024-") or day[-2:]!="01": raise ValueError("date outside exploratory scope")
    url=f"{BASE}/{kind}/{day.replace('-','/')}/BTCUSDT.csv.gz"
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"R11 historical research"}),timeout=60) as f:
        data=f.read(CAP+1)
    if len(data)>CAP: raise ValueError("compressed cap")
    return data

def positive(s):
    v=float(s)
    if not math.isfinite(v) or v<=0: raise ValueError("invalid price/amount")
    return v

def getlevels(row,side):
    return [(positive(row[f"{side}[{i}].price"]),positive(row[f"{side}[{i}].amount"])) for i in range(5)]

def parse_book(day,raw):
    """Minute boundary strictly before timestamp; 5s staleness limit; no lookahead."""
    start,end=day_bounds(day); start*=US; end*=US
    grid=[None]*1440; i=0; prev=None; last=None; n=ties=conflicts=skew=0; maxgap=0
    mins=set(); missing=0; group_ambiguous=False; group_snapshot=None
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
        reader=csv.DictReader(io.TextIOWrapper(f,encoding="utf-8-sig"))
        required={"exchange","symbol","timestamp","local_timestamp"}|{f"{s}[{i}].{k}" for s in ("asks","bids") for i in range(5) for k in ("price","amount")}
        if not required.issubset(reader.fieldnames or []): raise ValueError("book schema")
        for row in reader:
            n+=1
            if n>ROW_CAP: raise ValueError("book row cap")
            t,e=int(row["local_timestamp"]),int(row["timestamp"])
            if row["exchange"]!="binance-futures" or row["symbol"]!="BTCUSDT" or not start<=t<end or (prev is not None and t<prev): raise ValueError("book identity or receipt order")
            if prev is not None: maxgap=max(maxgap,t-prev)
            while i<1440 and start+i*60*US<=t:
                boundary=start+i*60*US
                if last is not None and boundary-last[0]<=5*US: grid[i]=last
                i+=1
            snapshot=None
            if any(not row[k] for k in required if k not in ("exchange","symbol","timestamp","local_timestamp")):
                missing+=1
            else:
                asks,bids=getlevels(row,"asks"),getlevels(row,"bids")
                if not all(asks[j][0]<asks[j+1][0] and bids[j][0]>bids[j+1][0] for j in range(4)) or bids[0][0]>=asks[0][0]: raise ValueError("book price order/cross")
                snapshot=(t,asks,bids)
            if prev==t:
                ties+=1
                if group_snapshot!=snapshot:
                    conflicts+=1
                    group_ambiguous=True
            else:
                group_ambiguous=False
                group_snapshot=snapshot
            skew+=e>t
            if e>t: group_ambiguous=True
            prev=t
            # Never choose a state inside an ambiguous receipt group; wait for strictly later valid state.
            last=snapshot if not group_ambiguous and e<=t else None
            mins.add((t-start)//(60*US))
    while i<1440:
        boundary=start+i*60*US
        if last is not None and boundary-last[0]<=5*US: grid[i]=last
        i+=1
    valid=[x for x in grid if x is not None]
    if len(mins)<1400 or len(valid)<1400 or skew: raise ValueError(f"book coverage/conflict: minutes={len(mins)} valid={len(valid)} ties_conflict={conflicts} skew={skew}")
    bd=[sum(p*q for p,q in x[2]) for x in valid]; ad=[sum(p*q for p,q in x[1]) for x in valid]
    return grid,dict(rows=n,coverage_minutes=len(mins),valid_boundary_samples=len(valid),missing_levels_rows=missing,receipt_ties=ties,conflicting_ties=conflicts,event_after_receipt=skew,max_gap_seconds=maxgap/US,minute_sample_bid_depth_median=statistics.median(bd),minute_sample_ask_depth_median=statistics.median(ad),minute_sample_bid_depth_p10=sorted(bd)[int(.1*(len(bd)-1))])

def parse_trades(day,raw):
    start,end=day_bounds(day); start*=US; end*=US
    buy=[0.]*1440; sell=[0.]*1440; n=ties=skew=missing=0; prev=None; last_id=None; duplicate_ids=0; mins=set()
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
        reader=csv.DictReader(io.TextIOWrapper(f,encoding="utf-8-sig"))
        if not {"exchange","symbol","timestamp","local_timestamp","id","side","price","amount"}.issubset(reader.fieldnames or []): raise ValueError("trade schema")
        for row in reader:
            n+=1
            if n>ROW_CAP: raise ValueError("trade row cap")
            t,e=int(row["local_timestamp"]),int(row["timestamp"])
            if row["exchange"]!="binance-futures" or row["symbol"]!="BTCUSDT" or not start<=t<end or (prev is not None and t<prev): raise ValueError("trade identity/receipt")
            ties+=prev==t; prev=t; skew+=e>t
            p,q=positive(row["price"]),positive(row["amount"])
            ident=row["id"]; missing+=not ident
            duplicate_ids+=bool(ident and ident==last_id); last_id=ident
            side=row["side"]
            if side not in ("buy","sell"): raise ValueError("unknown taker side")
            m=(t-start)//(60*US); mins.add(m)
            (buy if side=="buy" else sell)[m]+=p*q
    if len(mins)<1400 or skew or duplicate_ids or missing: raise ValueError(f"trade coverage/quality: minutes={len(mins)} skew={skew} adjacent_duplicate_ids={duplicate_ids} missing_ids={missing}")
    return buy,sell,dict(rows=n,coverage_minutes=len(mins),receipt_ties=ties,event_after_receipt=skew,missing_ids=missing,adjacent_duplicate_ids=duplicate_ids)

def main():
    results=[]
    for day in DAYS:
        for kind in ("book_snapshot_5","trades"):
            item=dict(day=day,kind=kind,status="BLOCKED")
            try:
                raw=download(day,kind)
                item.update(sha256=hashlib.sha256(raw).hexdigest(),compressed_bytes=len(raw))
                meta=parse_book(day,raw)[1] if kind=="book_snapshot_5" else parse_trades(day,raw)[2]
                item.update(meta,status="PASS")
            except Exception as exc: item["error"]=f"{type(exc).__name__}: {exc}"
            results.append(item)
    report=dict(scope="source-only historical 2024 two dates; no outcomes",results=results,all_pass=all(x["status"]=="PASS" for x in results),limitations=["vendor reconstructed top five; crossed levels removed upstream","not full L2 or actual order additions; depth changes mix cancellation, price movement, fills, new orders","trade ID check adjacent only; not proof of completeness","minute-boundary depth sampled equally; not tick-weighted or full time integral","conflicting equal-receipt book states invalid until a strictly later valid snapshot; no arbitrary ordering","no raw redistribution"])
    pathlib.Path("r11c_preflight.json").write_text(json.dumps(report,indent=2)+"\n"); print(json.dumps(report,indent=2))
    return 0 if report["all_pass"] else 1
if __name__=="__main__": raise SystemExit(main())
