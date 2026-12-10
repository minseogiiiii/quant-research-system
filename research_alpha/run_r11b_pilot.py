"""R11B frozen, historical-only observed OI mechanism test."""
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
PROTOCOL=HERE/"r11b_pilot_protocol.json"
AUDIT=HERE/"evidence/r11bc_preflight_20261210.json"
OUT=pathlib.Path("r11b_pilot.json")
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
    if quality["event_after_arrival"] or quality["arrival_ties"]:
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
        grid=observed_grid(((int(x["local_timestamp"]),x["open_interest"]) for x in reader),start*1_000_000)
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

def main():
    selftest()
    audit=json.loads(AUDIT.read_text())["report"]
    expected={x["day"]:x["sha256"] for x in audit["results"] if x["kind"]=="derivative_ticker" and x["status"]=="SCHEMA_PASS"}
    if set(expected)!={"2024-01-01","2024-07-01"}: raise ValueError("preflight prerequisite missing")
    groups=defaultdict(list); blocked=[]; provenance=[]
    counts=dict(base_events=0,oi_eligible_events=0,treatment_candidates=0,control_candidates=0)
    for m in range(1,13):
        day=f"2024-{m:02d}-01"
        try:
            op,cl,vol,buy,qvol,grid,kh,rh,quality=inputs(day)
            if day in expected and rh!=expected[day]: raise ValueError("preflight hash drift")
            a,c,base,eligible=candidates(op,cl,vol,buy,qvol,grid)
            pairs=pair_indices(a,c)
            counts["base_events"]+=base; counts["oi_eligible_events"]+=eligible
            counts["treatment_candidates"]+=len(a); counts["control_candidates"]+=len(c)
            for t,u in pairs:
                groups[day].append((1-op[t+31]/op[t+1],1-op[u+31]/op[u+1]))
            provenance.append(dict(day=day,perp_sha256=kh,ticker_sha256=rh,
                  ticker_rows=quality["rows"],oi_changes=quality["oi_value_changes"],
                  eligible_grid_minutes=sum(x is not None for x in grid),pairs=len(pairs)))
        except Exception as exc:
            blocked.append(dict(day=day,error=f"{type(exc).__name__}: {exc}"))
    g=list(groups.values()); pairs=[p for day in g for p in day]
    result=dict(scope="exploratory; vendor receipt; not execution or holdout",protocol_sha256=hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
       code_sha256=hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),validated_days=len(provenance),blocked=blocked,
       provenance=provenance,paired_days=len(g),pairs=len(pairs),**counts,
       decision="INCONCLUSIVE",alpha_status="NO_CONFIRMED_EXECUTABLE_ALPHA")
    if pairs:
        a=st.mean(x for x,y in pairs); c=st.mean(y for x,y in pairs); d=st.mean(x-y for x,y in pairs)
        rng=random.Random(1102); boot=[]
        for _ in range(2000):
            sample=[p for _ in g for p in rng.choice(g)]
            boot.append(st.mean(x-y for x,y in sample))
        boot.sort(); ci=[boot[int((len(boot)-1)*p)] for p in (.025,.975)]
        result.update(mean_treated_bps=a*1e4,mean_control_bps=c*1e4,paired_difference_bps=d*1e4,
                      cluster_ci95_bps=[x*1e4 for x in ci],hypothetical_cost_haircut_bps={str(k):a*1e4-k for k in (10,25,50)})
        if not blocked and len(pairs)>=20 and len(g)>=8:
            result["decision"]="EXPLORATORY_MECHANISM_SUPPORT" if a>0 and d>0 and ci[0]>0 else "MECHANISM_NOT_SUPPORTED"
    OUT.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))
    return 1 if blocked else 0
if __name__=="__main__": raise SystemExit(main())
