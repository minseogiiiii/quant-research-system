"""R11B-2 exploratory tie-policy revision and quote benchmark."""
import csv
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
from preflight import BASE as BINANCE, fetch, verify_csv, day_bounds
from r11bc_preflight import BASE as TARDIS, download, check

HERE=pathlib.Path(__file__).resolve().parent
PROTOCOL=HERE/"r11b2_protocol.json"
AUDIT=HERE/"evidence/r11bc_preflight_20261210.json"
OUT=pathlib.Path("r11b2_report.json")
AGE=180_000_000
N=1440

def observed_grid(rows,start,n=N):
    """Strictly prior receipt; initial carried value is not a change."""
    grid=[None]*n
    idx=0; prior=None; last_change=None; last_ts=None
    for t,v in rows:
        if last_ts is not None and t<last_ts:
            raise ValueError("arrival reversed")
        last_ts=t
        while idx<n and start+idx*60_000_000<=t:
            boundary=start+idx*60_000_000
            if last_change is not None and boundary-last_change<=AGE:
                grid[idx]=prior
            idx+=1
        if not v:
            prior=None; last_change=None
            continue
        v=float(v)
        if not math.isfinite(v) or v<=0:
            raise ValueError("invalid OI")
        if prior is not None and v!=prior:
            last_change=t
        prior=v
    while idx<n:
        boundary=start+idx*60_000_000
        if last_change is not None and boundary-last_change<=AGE:
            grid[idx]=prior
        idx+=1
    return grid

def selftest():
    # Change at exact boundary is not available until next boundary.
    s=0
    rows=[(1,"100"),(60_000_000,"99"),(120_000_000,"99"),(240_000_000,"98")]
    assert observed_grid(rows,s,7)==[None,None,99.,99.,99.,98.,98.]
    assert observed_grid(rows[:3],s,4)==observed_grid(rows,s,4)
    assert observed_grid([(1,"100"),(2,"99"),(3,"")],s,3)==[None,None,None]
    assert observed_grid([(1,"100"),(2,"99"),(3,"99")],s,5)==[None,99.,99.,99.,None]
    assert pair_indices([(60,0.,.2,.001,1.)],[(120,0.,.2,.001,1.)])==[(60,120)]
    assert not pair_indices([(60,0.,.2,.001,1.)],[(104,0.,.2,.001,1.)])

def inputs(day):
    kurl=f"{BINANCE}/futures/um/daily/klines/BTCUSDT/1m/BTCUSDT-1m-{day}.zip"
    url=f"{TARDIS}/derivative_ticker/{day.replace('-','/')}/BTCUSDT.csv.gz"
    k=fetch(kurl); raw=download(url)
    kh=hashlib.sha256(k).hexdigest(); rh=hashlib.sha256(raw).hexdigest()
    if fetch(kurl+".CHECKSUM",4096).decode().split()[0].lower()!=kh:
        raise ValueError("publisher checksum mismatch")
    verify_csv(k,"perp",day)
    quality=check(day,"derivative_ticker",raw)
    if quality["event_after_arrival"]:
        raise ValueError("ambiguous event or receipt time")
    with zipfile.ZipFile(io.BytesIO(k)) as z:
        names=[x for x in z.namelist() if x.endswith(".csv")]
        rows=list(csv.reader(io.StringIO(z.read(names[0]).decode("utf-8-sig"))))
    if rows[0][0] in ("open_time","Open time"): rows=rows[1:]
    op=[float(x[1]) for x in rows]; cl=[float(x[4]) for x in rows]
    vol=[float(x[5]) for x in rows]; buy=[float(x[9]) for x in rows]
    qvol=[float(x[7]) for x in rows]
    if not all(math.isfinite(x) and x>=0 for x in qvol):
        raise ValueError("invalid quote volume")
    start,_=day_bounds(day)
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
        reader=csv.DictReader(io.TextIOWrapper(gz,encoding="utf-8-sig"))
        grid=observed_grid(unique_oi(reader),start*1_000_000)
    return op,cl,vol,buy,qvol,grid,kh,rh,quality

def candidates(op,cl,vol,buy,qvol,grid):
    a=[]; c=[]; base=eligible=0
    for t in range(60,N-31):
        ret=cl[t-1]/op[t-10]-1
        v=sum(vol[t-10:t])
        if ret>-.002 or v<=0: continue
        imb=1-2*sum(buy[t-10:t])/v
        if imb<.10: continue
        base+=1
        if grid[t] is None or grid[t-10] is None: continue
        q=sum(qvol[t-10:t])
        if q<=0: continue
        eligible+=1
        d=grid[t]/grid[t-10]-1
        rms=math.sqrt(sum(math.log(cl[i]/op[i])**2 for i in range(t-10,t))/10)
        row=(t,ret,imb,rms,math.log(q))
        if d<=-.0015: a.append(row)
        elif abs(d)<=.0005: c.append(row)
    return a,c,base,eligible

def pair_indices(a,c):
    used=[]; pairs=[]
    calipers=(.002,.2,.001,math.log(4))
    for row in a:
        t=row[0]
        if any(abs(t-u)<45 for u in used): continue
        choices=[]
        for control in c:
            u=control[0]
            if abs(t-u)<45 or any(abs(u-x)<45 for x in used): continue
            ds=[abs(x-y)/k for x,y,k in zip(row[1:],control[1:],calipers)]
            if max(ds)<=1: choices.append((sum(ds),u))
        if choices:
            _,u=min(choices); used.extend([t,u]); pairs.append((t,u))
    return pairs


def unique_oi(rows):
    prev=None; val=None
    for row in rows:
        t=int(row["local_timestamp"])
        raw=row["open_interest"]
        v=float(raw) if raw else None
        if v is not None and (not math.isfinite(v) or v<=0): raise ValueError("invalid OI")
        if prev is not None and t<prev: raise ValueError("receipt reversed")
        if t==prev:
            if v!=val: raise ValueError("tied OI conflict")
            continue
        prev,val=t,v
        yield t,raw

def schedule(a):
    out=[]; last=-1000; excluded=0
    for row in a:
        t=row[0]
        if t-last<45: continue
        if any(t+1<=f<=t+31 for f in (0,480,960,1440)):
            excluded+=1; continue
        out.append(t); last=t
    return out,excluded

def quotes(day, targets):
    url=f"{TARDIS}/quotes/{day.replace('-','/')}/BTCUSDT.csv.gz"
    raw=download(url)
    start,end=day_bounds(day); start*=1_000_000; end*=1_000_000
    times=sorted(set(targets))
    found={}; i=0; n=0; last=None; minutes=set(); skew=0; ties=0
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
        reader=csv.DictReader(io.TextIOWrapper(gz,encoding="utf-8-sig"))
        for row in reader:
            n+=1
            if n>5_000_000: raise ValueError("quote row cap")
            t=int(row["local_timestamp"]); e=int(row["timestamp"])
            if row["exchange"]!="binance-futures" or row["symbol"]!="BTCUSDT" or not start<=t<end or (last is not None and t<last):
                raise ValueError("quote identity/time")
            ties+=last==t; last=t; skew+=e>t
            minutes.add((t-start)//60_000_000)
            a,b,aq,bq=(float(row[k]) for k in ("ask_price","bid_price","ask_amount","bid_amount"))
            if not all(math.isfinite(x) and x>0 for x in (a,b,aq,bq)) or a<=b: raise ValueError("invalid quote")
            while i<len(times) and start+times[i]*60_000_000<=t:
                target=start+times[i]*60_000_000
                if t-target<=2_000_000 and e<=t:
                    found[times[i]]=(a,b,aq,bq)
                i+=1
    if len(minutes)<1400: raise ValueError("quote minute coverage")
    return found,dict(sha256=hashlib.sha256(raw).hexdigest(),rows=n,minutes=len(minutes),event_after_arrival=skew,receipt_ties=ties)

def quote_pnl(entry,exit):
    ea,eb,eaq,ebq=entry; xa,xb,xaq,xbq=exit
    qty=1000/eb
    if min(ebq,xaq)<qty: return None
    gross=(1-xa/eb)*10000
    fee=5*(1+xa/eb)
    mid=(1-(xa+xb)/(ea+eb))*10000
    return gross,fee,mid

def ci_days(g,seed=1102):
    if not g: return None
    rng=random.Random(seed); boot=[]
    for _ in range(2000):
        sample=[v for _ in g for v in rng.choice(g)]
        boot.append(st.mean(sample))
    boot.sort()
    return [boot[int((len(boot)-1)*p)] for p in (.025,.975)]

def main():
    selftest()
    assert list(unique_oi([{"local_timestamp":"1","open_interest":"2"},{"local_timestamp":"1","open_interest":"2.0"}]))==[(1,"2")]
    try:
        list(unique_oi([{"local_timestamp":"1","open_interest":"2"},{"local_timestamp":"1","open_interest":"3"}]))
        raise AssertionError("tie conflict accepted")
    except ValueError: pass
    assert schedule([(100,),(101,),(145,)])[0]==[100,145]
    assert abs(quote_pnl((101,100,100,100),(99,98,100,100))[0]-100)<1e-9
    old=json.loads((HERE/"evidence/r11b_pilot_20261210.json").read_text())["report"]
    diag=json.loads((HERE/"evidence/r11b_clock_diagnostic_20261211.json").read_text())["report"]
    pinned={x["day"]:x["ticker_sha256"] for x in old["provenance"]}
    pinned.update({x["day"]:x["sha256"] for x in diag["results"]})
    prior={x["day"]:x for x in old["provenance"]}
    qpin={x["day"]:x["sha256"] for x in json.loads(AUDIT.read_text())["report"]["results"] if x["kind"]=="quotes"}
    matched={}; economics={}; provenance=[]; blocked=[]; qblocked=[]
    total=dict(base_events=0,oi_eligible_events=0,treatment_candidates=0,control_candidates=0,scheduled=0,funding_boundary_excluded=0,unpriced=0,insufficient_displayed_size=0)
    for m in range(1,13):
        day=f"2024-{m:02d}-01"
        try:
            op,cl,vol,buy,qvol,grid,kh,rh,quality=inputs(day)
            if rh!=pinned[day]: raise ValueError("ticker hash drift")
            a,c,base,eligible=candidates(op,cl,vol,buy,qvol,grid)
            pairs=pair_indices(a,c)
            if day in prior and (kh!=prior[day]["perp_sha256"] or len(pairs)!=prior[day]["pairs"] or sum(x is not None for x in grid)!=prior[day]["eligible_grid_minutes"]): raise ValueError("original accepted day mismatch")
            matched[day]=[(1-op[t+31]/op[t+1],1-op[u+31]/op[u+1]) for t,u in pairs]
            total["base_events"]+=base; total["oi_eligible_events"]+=eligible
            total["treatment_candidates"]+=len(a); total["control_candidates"]+=len(c)
            sched,excluded=schedule(a)
            total["scheduled"]+=len(sched); total["funding_boundary_excluded"]+=excluded
            item=dict(day=day,ticker_sha256=rh,perp_sha256=kh,oi_receipt_ties=quality["arrival_ties"],pairs=len(pairs),scheduled=len(sched))
            provenance.append(item)
        except Exception as exc:
            blocked.append(dict(day=day,error=f"{type(exc).__name__}: {exc}")); continue
        try:
            q,meta=quotes(day,[v for t in sched for v in (t+1,t+31)])
            if day in qpin and meta["sha256"]!=qpin[day]: raise ValueError("quote hash drift")
            item["quotes"]=meta
            results=[]
            for t in sched:
                if t+1 not in q or t+31 not in q:
                    total["unpriced"]+=1; continue
                pnl=quote_pnl(q[t+1],q[t+31])
                if pnl is None:
                    total["insufficient_displayed_size"]+=1; continue
                results.append(pnl)
            economics[day]=results
            item["priced"]=len(results)
        except Exception as exc:
            qblocked.append(dict(day=day,error=f"{type(exc).__name__}: {exc}"))
            total["unpriced"]+=len(sched)
    report=dict(scope="post-outcome exploratory revision; no execution or holdout",protocol_sha256=hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),code_sha256=hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),validated_days=len(provenance),blocked=blocked,quote_blocked=qblocked,provenance=provenance,**total,alpha_status="NO_CONFIRMED_EXECUTABLE_ALPHA")
    g=[v for v in matched.values() if v]; p=[x for v in g for x in v]
    oldp=[x for k,v in matched.items() if k in prior for x in v]
    if oldp:
        report["original_eight_day_reconciliation"]=dict(pairs=len(oldp),mean_treated_bps=st.mean(x for x,y in oldp)*1e4,mean_control_bps=st.mean(y for x,y in oldp)*1e4,exact_within_1e_9=len(oldp)==old["pairs"] and abs(st.mean(x for x,y in oldp)*1e4-old["mean_treated_bps"])<1e-9 and abs(st.mean(y for x,y in oldp)*1e4-old["mean_control_bps"])<1e-9)
    if p:
        report["matched"]=dict(pairs=len(p),days=len(g),mean_treated_bps=st.mean(x for x,y in p)*1e4,mean_control_bps=st.mean(y for x,y in p)*1e4,delta_bps=st.mean(x-y for x,y in p)*1e4,ci95_bps=ci_days([[(x-y)*1e4 for x,y in v] for v in g]))
    eg=[v for v in economics.values() if v]; ep=[x for v in eg for x in v]
    if ep:
        net=st.mean(g-f for g,f,m in ep)
        report["quote_economics"]=dict(priced=len(ep),days=len(eg),gross_bps=st.mean(g for g,f,m in ep),mid_bps=st.mean(m for g,f,m in ep),fee_bps=st.mean(f for g,f,m in ep),net_bps=net,stress_net_bps={str(k):net-k for k in (0,5,15,40)},stress15_ci95_bps=ci_days([[g-f-15 for g,f,m in v] for v in eg],1103),positive_after_fee=sum(g-f>0 for g,f,m in ep),worst_after_fee_bps=min(g-f for g,f,m in ep))
    report["decision"]="INCONCLUSIVE" if blocked or qblocked or total["unpriced"] or total["insufficient_displayed_size"] or not report.get("original_eight_day_reconciliation",{}).get("exact_within_1e_9") or not ep else ("STOP_NEGATIVE_STRESS" if report["quote_economics"]["stress_net_bps"]["15"]<=0 else "EXPLORATORY_ONLY_NO_PROMOTION")
    OUT.write_text(json.dumps(report,indent=2)+"\n"); print(json.dumps(report,indent=2))
    return 1 if blocked or qblocked else 0
if __name__=="__main__": raise SystemExit(main())
