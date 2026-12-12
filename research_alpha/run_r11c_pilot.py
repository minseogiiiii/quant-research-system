"""R11C frozen chronological depth feature test. Exploratory only."""
import csv,gzip,hashlib,io,json,math,pathlib,random,statistics as st
from concurrent.futures import ProcessPoolExecutor
from r11c_preflight import download,parse_book,parse_trades,US
from preflight import day_bounds,verify_csv
HERE=pathlib.Path(__file__).resolve().parent
PROTOCOL=HERE/"r11c_pilot_protocol.json"
AUDIT=HERE/"evidence/r11c_preflight_revised_20261211.json"
OUT=pathlib.Path("r11c_pilot.json")
DAYS=[f"2024-{m:02d}-01" for m in range(1,13)]

def mid(b):
    return (b[1][0][0]+b[2][0][0])/2

def depth(b):
    return sum(p*q for p,q in b[2])

def features(book,buy,sell,liq,t):
    past=book[t-5:t+1]
    if any(x is None for x in past): return None
    prices=[mid(x) for x in past]
    ret=math.log(prices[-1]/prices[0])
    b=sum(buy[t-5:t]); s=sum(sell[t-5:t])
    if prices[-1]/prices[0]-1>-.001 or s<=0 or (s-b)/(s+b)<.10: return None
    rms=math.sqrt(sum(math.log(y/x)**2 for x,y in zip(prices,prices[1:]))/5)
    l=sum(liq[t-5:t])
    base=[ret,rms,(s-b)/(s+b),math.log(s),math.log1p(l)]
    return base+[math.log(s/depth(past[0])),math.log(depth(past[-1])/depth(past[0]))]

def events(book,buy,sell,liq):
    output=[]; missing=0; funding=0; last=-100
    for t in range(5,1429):
        x=features(book,buy,sell,liq,t)
        if x is None or t-last<15: continue
        if any(t+1<=f<=t+11 for f in (0,480,960,1440)):
            funding+=1; continue
        last=t
        entry,exit=book[t+1],book[t+11]
        if entry is None or exit is None:
            missing+=1; continue
        y=1e4*(mid(exit)/mid(entry)-1)
        output.append((x,y,entry,exit))
    return output,missing,funding

def source_day(args):
    day,pinned=args
    item=dict(day=day,status="BLOCKED")
    try:
        data=download(day,"book_snapshot_5")
        bh=hashlib.sha256(data).hexdigest()
        if (day,"book_snapshot_5") in pinned and bh!=pinned[(day,"book_snapshot_5")]: raise ValueError("book hash drift")
        book,bmeta=parse_book(day,data); del data
        data=download(day,"trades"); th=hashlib.sha256(data).hexdigest()
        if (day,"trades") in pinned and th!=pinned[(day,"trades")]: raise ValueError("trade hash drift")
        buy,sell,tmeta=parse_trades(day,data); del data
        data=download(day,"liquidations"); lh=hashlib.sha256(data).hexdigest()
        lmeta=verify_csv(data,"liquidations",day)
        if lmeta["negative_latency_rows"]: raise ValueError("liquidation event after receipt")
        start,_=day_bounds(day); start*=US
        liq=[0.]*1440
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
            for r in csv.DictReader(io.TextIOWrapper(f,encoding="utf-8-sig")):
                if r["side"]=="sell":
                    m=(int(r["local_timestamp"])-start)//(60*US)
                    liq[m]+=float(r["price"])*float(r["amount"])
        output,missing,funding=events(book,buy,sell,liq)
        item.update(status="PASS",book_sha256=bh,trade_sha256=th,liquidation_sha256=lh,
                    book_meta=bmeta,trade_meta=tmeta,liquidation_rows=lmeta["rows"],
                    eligible_events=len(output),missing_outcomes=missing,funding_boundary_excluded=funding)
        return item,output
    except Exception as exc:
        item["error"]=f"{type(exc).__name__}: {exc}"
        return item,[]

def solve(a,b):
    a=[list(row)+[y] for row,y in zip(a,b)]; n=len(b)
    for i in range(n):
        k=max(range(i,n),key=lambda j:abs(a[j][i]))
        a[i],a[k]=a[k],a[i]
        pivot=a[i][i]
        if abs(pivot)<1e-12: raise ValueError("singular ridge")
        a[i]=[x/pivot for x in a[i]]
        for j in range(n):
            if j==i: continue
            f=a[j][i]
            a[j]=[x-f*y for x,y in zip(a[j],a[i])]
    return [row[-1] for row in a]

def train(rows,n):
    X=[r[0][:n] for r in rows]; Y=[r[1] for r in rows]
    means=[st.mean(x[j] for x in X) for j in range(n)]
    scales=[st.pstdev(x[j] for x in X) or 1. for j in range(n)]
    Z=[[1.]+[(x[j]-means[j])/scales[j] for j in range(n)] for x in X]
    gram=[[sum(z[i]*z[j] for z in Z)+(1 if i==j and i>0 else 0) for j in range(n+1)] for i in range(n+1)]
    rhs=[sum(z[i]*y for z,y in zip(Z,Y)) for i in range(n+1)]
    beta=solve(gram,rhs)
    return means,scales,beta

def pred(model,x):
    means,scales,beta=model
    return beta[0]+sum(b*(v-m)/s for b,v,m,s in zip(beta[1:],x,means,scales))

def econ(prediction,entry,exit):
    if abs(prediction)<=25: return None
    long=prediction>0
    ep,eq=entry[1 if long else 2][0]
    xp,xq=exit[2 if long else 1][0]
    qty=1000/ep
    if min(eq,xq)<qty: return "SIZE"
    gross=(xp/ep-1)*(1 if long else -1)*1e4
    fee=5*(1+xp/ep)
    return gross,fee,gross-fee-15

def cluster_ci(groups):
    g=[x for x in groups if x]
    if not g: return None
    rng=random.Random(1104); boot=[]
    for _ in range(2000):
        s=[v for _ in g for v in rng.choice(g)]
        boot.append(st.mean(s))
    boot.sort()
    return [boot[int((len(boot)-1)*p)] for p in (.025,.975)]

def summarize_econ(rows):
    trades=[x for x in rows if isinstance(x,tuple)]
    out=dict(scored=len(rows),signals=sum(x is not None for x in rows),size_blocked=sum(x=="SIZE" for x in rows),priced=len(trades))
    if trades:
        out.update(mean_gross_bps=st.mean(x[0] for x in trades),mean_fee_bps=st.mean(x[1] for x in trades),
                   mean_net_stress_bps=st.mean(x[2] for x in trades),total_net_stress_bps=sum(x[2] for x in trades),
                   worst_net_stress_bps=min(x[2] for x in trades),positive_net=sum(x[2]>0 for x in trades))
    return out

def selftest():
    # Test linear solver and train-only feature transform.
    assert solve([[2.,0.],[0.,4.]],[6.,8.])==[3.,2.]
    m=train([([0.],1.,None,None),([1.],3.,None,None),([2.],5.,None,None)],1)
    assert abs(pred(m,[1.])-3)<1e-10
    assert econ(25,(0,[(101,100)],[(100,100)]),(0,[(101,100)],[(100,100)])) is None
    assert econ(26,(0,[(101,0.01)],[(100,100)]),(0,[(101,100)],[(100,100)]))=="SIZE"
    # Build a synthetic full minute grid; exact boundary is excluded; conflicting receipt invalidates the boundary.
    day="2024-01-01"; start=day_bounds(day)[0]*US
    header=["exchange","symbol","timestamp","local_timestamp"]+[f"{s}[{i}].{k}" for i in range(5) for s in ("asks","bids") for k in ("price","amount")]
    buf=io.StringIO(); w=csv.writer(buf); w.writerow(header)
    def row(t,qty):
        return ["binance-futures","BTCUSDT",t,t]+[v for i in range(5) for v in (101+i,qty,100-i,qty)]
    for i in range(1,1440):
        t=start+i*60*US-US
        w.writerow(row(t,10))
        if i==120: w.writerow(row(t,11))
    grid,meta=parse_book(day,gzip.compress(buf.getvalue().encode()))
    assert grid[120] is None and grid[121] is not None and meta["conflicting_ties"]==1

def main():
    selftest()
    audit=json.loads(AUDIT.read_text())["report"]
    if not audit["all_pass"]: raise ValueError("source preflight blocked")
    pinned={(x["day"],x["kind"]):x["sha256"] for x in audit["results"]}
    if len(pinned)!=4: raise ValueError("unexpected pinned source list")
    with ProcessPoolExecutor(max_workers=3) as pool:
        result=list(pool.map(source_day,[(day,pinned) for day in DAYS]))
    meta=[m for m,_ in result]
    train_rows=[r for m,rows in result[:6] for r in rows]
    test_days=[(m["day"],rows) for m,rows in result[6:]]
    test_rows=[r for _,rows in test_days for r in rows]
    report=dict(scope="reused 2024 chronological exploratory only",protocol_sha256=hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
      code_sha256=hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),
      parser_sha256=hashlib.sha256((HERE/"r11c_preflight.py").read_bytes()).hexdigest(),
      selftest="PASS",provenance=meta,validated_days=sum(m["status"]=="PASS" for m in meta),
      train_events=len(train_rows),eval_events=len(test_rows),train_days=sum(bool(rows) for _,rows in result[:6]),eval_days=sum(bool(rows) for _,rows in test_days),
      missing_outcomes=sum(m.get("missing_outcomes",0) for m in meta),decision="INCONCLUSIVE",alpha_status="NO_CONFIRMED_EXECUTABLE_ALPHA")
    if train_rows and test_rows:
        baseline=train(train_rows,5); aug=train(train_rows,7)
        groups=[]; be=[]; ae=[]; absb=[]; absa=[]; sqb=[]; sqa=[]; daily=[]
        for day,rows in test_days:
            g=[]
            for x,y,entry,exit in rows:
                b=pred(baseline,x[:5]); a=pred(aug,x)
                e0=(y-b)**2; e1=(y-a)**2
                g.append(e0-e1); sqb.append(e0); sqa.append(e1)
                absb.append(abs(y-b)); absa.append(abs(y-a))
                be.append(econ(b,entry,exit)); ae.append(econ(a,entry,exit))
            groups.append(g)
            daily.append(dict(day=day,events=len(g),mse_reduction_bps2=st.mean(g) if g else None))
        ci=cluster_ci(groups); mse0=st.mean(sqb); mse1=st.mean(sqa)
        report["predictive"]=dict(baseline_mse_bps2=mse0,augmented_mse_bps2=mse1,delta_bps2=mse0-mse1,
            mse_reduction_percent=100*(1-mse1/mse0) if mse0 else None,
            baseline_mae_bps=st.mean(absb),augmented_mae_bps=st.mean(absa),delta_cluster_ci95_bps2=ci,daily=daily)
        report["economics"]=dict(baseline=summarize_econ(be),augmented=summarize_econ(ae))
        if report["validated_days"]==12 and report["missing_outcomes"]==0 and min(report["train_events"],report["eval_events"])>=30 and min(report["train_days"],report["eval_days"])>=4:
            report["decision"]="EXPLORATORY_INCREMENTAL_SUPPORT" if mse0>mse1 and ci[0]>0 else "NO_INCREMENTAL_SUPPORT"
    OUT.write_text(json.dumps(report,indent=2)+"\n"); print(json.dumps(report,indent=2))
    return 0 if report["validated_days"]==12 else 1
if __name__=="__main__": raise SystemExit(main())
