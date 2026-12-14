"""R11D fixed-day same-fiat spot quote feasibility; no strategy or fill claim."""
import csv,gzip,hashlib,io,json,math,pathlib,statistics,urllib.request
from collections import Counter
from preflight import day_bounds
HERE=pathlib.Path(__file__).resolve().parent
P=HERE/"r11d_spot_protocol.json"
US=1_000_000
N=86400
CAP=128*1024*1024
FEES=(0,5,10,25,50)
DAYS=("2024-01-01","2024-07-01")
VENUES=(("kraken","XBT-USD","XBT/USD"),("bitstamp","BTCUSD","BTCUSD"))
def download(day,venue,symbol):
    if day not in DAYS or (venue,symbol) not in [(x,y) for x,y,_ in VENUES]:raise ValueError("scope")
    url=f"https://datasets.tardis.dev/v1/{venue}/quotes/{day.replace('-','/')}/{symbol}.csv.gz"
    req=urllib.request.Request(url,headers={"User-Agent":"R11 historical research"})
    with urllib.request.urlopen(req,timeout=45) as f:raw=f.read(CAP+1)
    if len(raw)>CAP:raise ValueError("compressed cap")
    return raw
def grid(day,venue,symbol,raw):
    start,end=day_bounds(day);start*=US;end*=US
    samples=[None]*N
    idx=0;prev=None;last=None;group=None;amb=False
    counts=Counter();maxgap=0;minutes=set()
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
        rd=csv.DictReader(io.TextIOWrapper(f,encoding="utf-8-sig"))
        if not {"exchange","symbol","timestamp","local_timestamp","ask_price","bid_price","ask_amount","bid_amount"}.issubset(rd.fieldnames or []):raise ValueError("schema")
        for row in rd:
            counts["rows"]+=1
            if counts["rows"]>5_000_000:raise ValueError("row cap")
            if row["exchange"]!=venue or row["symbol"]!=symbol:raise ValueError("identity mismatch: "+row["exchange"]+"/"+row["symbol"])
            t,e=int(row["local_timestamp"]),int(row["timestamp"])
            if not start<=t<end or (prev is not None and t<prev):raise ValueError("receipt order or date")
            while idx<N and start+idx*US<=t:
                if last is not None and start+idx*US-last[0]<=2*US:samples[idx]=last
                idx+=1
            vals=tuple(float(row[k]) if row[k] else float("nan") for k in ("ask_price","bid_price","ask_amount","bid_amount"))
            invalid=not all(math.isfinite(v) and v>0 for v in vals) or vals[0]<=vals[1]
            counts["invalid_quote_rows"]+=invalid
            counts["event_after_receipt"]+=e>t
            counts["equal_event_receipt"]+=e==t
            snapshot=None if invalid or e>t else (t,*vals)
            if prev is not None:maxgap=max(maxgap,t-prev)
            if prev==t:
                counts["receipt_ties"]+=1
                if group!=snapshot:amb=True;counts["conflicting_ties"]+=1
            else:group=snapshot;amb=False
            if snapshot is None:amb=True
            last=None if amb else snapshot
            prev=t;minutes.add((t-start)//(60*US))
    while idx<N:
        if last is not None and start+idx*US-last[0]<=2*US:samples[idx]=last
        idx+=1
    if counts["rows"]==0 or len(minutes)<1400:raise ValueError("source coverage")
    return samples,dict(counts,observed_minutes=len(minutes),fresh_seconds=sum(x is not None for x in samples),max_receipt_gap_sec=maxgap/US,sha256=hashlib.sha256(raw).hexdigest(),compressed_bytes=len(raw))
def cross(buy,sell):
    # Equal BTC quantity, $1000 purchase, both top-level displayed sizes sufficient.
    _,ask,_,aq,_=buy;_,_,bid,_,bq=sell
    return 1e4*(bid/ask-1),min(aq,bq)>=1000/ask
def net(gross,fee):
    return gross-fee*(2+gross/1e4)-5
def quant(x,q):
    return x[int((len(x)-1)*q)] if x else None
def stats(xs):
    a=sorted(xs)
    return dict(n=len(a),median=quant(a,.5),p95=quant(a,.95),p99=quant(a,.99),max=max(a) if a else None)
def evaluate(a,b):
    directions=("buy_kraken_sell_bitstamp","buy_bitstamp_sell_kraken")
    rec={d:dict(gross=[],size_eligible=[],thresholds={str(f):0 for f in FEES},runs=0,longest=0,current=0,primary_delayed_valid=0,primary_delayed_positive=0) for d in directions}
    valid=0
    for i,(x,y) in enumerate(zip(a,b)):
        if x is None or y is None:
            for v in rec.values():v["current"]=0
            continue
        valid+=1
        for d,buy,sell,ba,sa in zip(directions,(x,y),(y,x),(a,b),(b,a)):
            g,size=cross(buy,sell);v=rec[d];v["gross"].append(g)
            if size:
                v["size_eligible"].append(g)
                for f in FEES:v["thresholds"][str(f)]+=net(g,f)>0
            hit=size and net(g,25)>0
            if hit:
                if not v["current"]:v["runs"]+=1
                v["current"]+=1;v["longest"]=max(v["longest"],v["current"])
                if i+1<len(a) and ba[i+1] is not None and sa[i+1] is not None:
                    gg,ss=cross(ba[i+1],sa[i+1])
                    v["primary_delayed_valid"]+=1;v["primary_delayed_positive"]+=ss and net(gg,25)>0
            else:v["current"]=0
    out={}
    for d,v in rec.items():
        out[d]=dict(gross_bps=stats(v["gross"]),size_eligible_gross_bps=stats(v["size_eligible"]),positive_seconds_after_fee_and_5bps_buffer=v["thresholds"],primary_contiguous_runs=v["runs"],primary_longest_run_seconds=v["longest"],primary_delayed_valid=v["primary_delayed_valid"],primary_delayed_positive=v["primary_delayed_positive"])
    return dict(paired_fresh_seconds=valid,paired_fresh_fraction=valid/N,directions=out)
def selftest():
    x=(0,100,99,20,20);y=(0,102,101,20,20)
    g,s=cross(x,y);assert abs(g-100)<1e-8 and s
    assert abs(net(g,25)-44.75)<1e-8
    assert not cross(x,(0,102,101,20,.01))[1]
    a=[x,None,x];b=[y,y,y]
    e=evaluate(a,b)["directions"]["buy_kraken_sell_bitstamp"]
    assert e["primary_contiguous_runs"]==2 and e["primary_delayed_valid"]==0
def main():
    selftest();results=[]
    for day in DAYS:
        item=dict(day=day,status="BLOCKED",sources=[])
        arrays=[]
        for venue,file_symbol,symbol in VENUES:
            m=dict(venue=venue,status="BLOCKED")
            try:
                raw=download(day,venue,file_symbol);m["sha256"]=hashlib.sha256(raw).hexdigest()
                arr,meta=grid(day,venue,symbol,raw)
                arrays.append(arr);m.update(meta,status="PASS")
            except Exception as exc:m["error"]=f"{type(exc).__name__}: {exc}"
            item["sources"].append(m)
        if len(arrays)==2:
            item.update(evaluate(*arrays))
            item["status"]="SCREEN_PASS" if item["paired_fresh_fraction"]>=.8 else "INSUFFICIENT_FRESH_COVERAGE"
        results.append(item)
    gate=all(x["status"]=="SCREEN_PASS" for x in results)
    hits=sum(v["positive_seconds_after_fee_and_5bps_buffer"]["25"] for x in results for v in x.get("directions",{}).values())
    report=dict(scope="two historical days, daily aggregated quote screen only; no actual arbitrage, no strategy",protocol_sha256=hashlib.sha256(P.read_bytes()).hexdigest(),selftest="PASS",results=results,source_gate=gate,primary_crossing_seconds=hits,decision=("STOP_THIS_TAKER_ROUTE" if hits==0 else "EXPLORATORY_ONLY") if gate else "INCONCLUSIVE",alpha_status="NO_CONFIRMED_EXECUTABLE_ALPHA",limitations=["no raw or per-event prices or timestamps exported","one-second samples, stale or missing feeds and market-data latency; not independent opportunities","historical fee schedule and access not verified; rebalance, capital and leg risk excluded","same vendor collection region is not executable clock alignment"])
    pathlib.Path("r11d_spot.json").write_text(json.dumps(report,indent=2)+"\n");print(json.dumps(report,indent=2))
    return 0 if gate else 1
if __name__=="__main__":raise SystemExit(main())
