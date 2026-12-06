"""R3 macro event mechanisms: bounded public historical read-only research."""
import datetime as dt
import hashlib
import json
import math
import random
import statistics as st
import sys
import time
import threading
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,urlopen
import run_event_regime as core
from run_validation import solve

HERE=Path(__file__).parent
START=dt.date(2021,1,1); END=dt.date(2025,1,1)
PRODUCTS=core.PRODUCTS
COSTS={"base":.0047,"adverse":.0094}
LOCK=threading.Lock(); NEXT=0.; RECEIPTS=[]
def sha(x):return hashlib.sha256(x).hexdigest()
def event_ts(date,kind):
    return int(dt.datetime.combine(date,dt.time(14) if kind=="FOMC" else dt.time(8,30),core.ET).timestamp())
def calendar():
    m=json.loads((HERE/"r3_calendar.json").read_text())
    events=sorted((dt.date.fromisoformat(x["date"]),x["kind"]) for x in m["events"])
    if len(events)!=128 or len(set(events))!=128 or any(not START<=d<END for d,k in events):raise ValueError("EVENT_SCOPE")
    for y in range(2021,2025):
        for k,n in (("CPI",12),("NFP",12),("FOMC",8)):
            if sum(d.year==y and z==k for d,z in events)!=n:raise ValueError("EVENT_COUNT")
    return events
def controls(events):
    dates={d for d,k in events}
    out={}
    for d,k in events:
        first=dt.date(2021 if d.year<=2022 else 2023,1,1)
        last=dt.date(2023 if d.year<=2022 else 2025,1,1)
        options=[d+dt.timedelta(days=n) for n in (-7,-14,-21,7,14,21)]
        out[d,k]=next(x for x in options if first<=x<last and x not in dates)
    return out
def fetch(p,t):
    global NEXT
    lo,hi=t-120*60,t+125*60
    if not core.epoch(START)<=lo<hi<=core.epoch(END):raise ValueError("PRICE_SCOPE")
    q=urlencode({"start":core.timestamp(lo),"end":core.timestamp(hi-1),"granularity":300})
    url="https://api.exchange.coinbase.com/products/"+p+"/candles?"+q
    for attempt in range(3):
        with LOCK:
            time.sleep(max(0,NEXT-time.monotonic()))
            NEXT=time.monotonic()+.22
        try:
            with urlopen(Request(url,headers={"User-Agent":"R3-research/1.0","Accept":"application/json"}),timeout=25) as res:
                if res.status!=200 or res.geturl()!=url:raise ValueError("HTTP_REDIRECT")
                raw=res.read(2_000_001)
            break
        except urllib.error.HTTPError as exc:
            if exc.code not in (429,500,502,503,504) or attempt==2:raise
            time.sleep(2**attempt)
    if len(raw)>2_000_000:raise ValueError("BYTE_LIMIT")
    bars=core.decode(json.loads(raw),lo,hi,300)
    with LOCK:
        RECEIPTS.append({"product":p,"center_utc":core.timestamp(t),"url":url,"sha256":sha(raw),"bytes":len(raw),"rows":len(bars)})
    return bars
def features(b,t):
    op=lambda m:b[t+m*60][0]
    cl=lambda m:b[t+m*60][3]
    vo=lambda m:b[t+m*60][4]
    pre=[math.log(cl(m)/cl(m-5)) for m in range(-115,0,5)]
    sig=max(st.stdev(pre)*math.sqrt(3),1e-6)
    shock=math.log(cl(10)/cl(-5))
    rec=math.log(cl(20)/cl(10))
    vr=(sum(vo(m) for m in range(0,25,5))+1e-9)/(sum(vo(m) for m in range(-25,0,5))+1e-9)
    y=op(120)/op(30)-1
    return {"shock":shock,"pre_sigma15":sig,"normalized_abs_shock":abs(shock)/sig,"recovery":rec,"recovery_ratio":-math.copysign(1,shock)*rec/max(abs(shock),sig),"log_relative_volume":math.log(vr),"return":y,"abs_return":abs(y),"abs60":abs(op(60)/op(0)-1),"volume_ratio60":sum(vo(m) for m in range(0,60,5))/max(sum(vo(m) for m in range(-60,0,5)),1e-9),"entry":op(30),"exit":op(120)}
def xvec(kind,a,b):
    return [float(kind=="CPI"),float(kind=="NFP"),a["shock"],math.log(a["pre_sigma15"]),math.log1p(a["normalized_abs_shock"]),a["log_relative_volume"],a["recovery_ratio"],b["shock"]/b["pre_sigma15"],b["recovery_ratio"]]
def fit(rows,k,target):
    xs=[r["x"][:k] for r in rows];ys=[r[target] for r in rows]
    mu=[st.mean(x[i] for x in xs) for i in range(k)]
    sd=[max(st.stdev(x[i] for x in xs),1e-12) for i in range(k)]
    a=[[ (v-m)/s for v,m,s in zip(x,mu,sd,strict=True)] for x in xs]
    y=st.mean(ys);n=len(a)
    lhs=[[sum(x[i]*x[j] for x in a)/n+(.1 if i==j else 0.) for j in range(k)] for i in range(k)]
    rhs=[sum(x[i]*(v-y) for x,v in zip(a,ys,strict=True))/n for i in range(k)]
    return {"mean":mu,"sd":sd,"coef":solve(lhs,rhs) if k else [],"intercept":y}
def predict(m,x):
    k=len(m["coef"])
    return m["intercept"]+sum(c*(v-a)/s for c,v,a,s in zip(m["coef"],x[:k],m["mean"],m["sd"],strict=True))
def ci(rows,vals,alpha=.05):
    groups={}
    for r,v in zip(rows,vals,strict=True):
        groups.setdefault(r["date"][:7],[]).append(v)
    a=[(sum(v),len(v)) for v in groups.values()]
    rng=random.Random(20261206);out=[]
    for _ in range(10000):
        draws=[a[rng.randrange(len(a))] for _ in a]
        out.append(sum(x for x,n in draws)/sum(n for x,n in draws))
    out.sort()
    return [out[int(alpha/2*len(out))],out[min(len(out)-1,int((1-alpha/2)*len(out)))]]
def trade(rows,active,c):
    vals=[(1+r["return"])*(1-c)/(1+c)-1 if a else 0. for r,a in zip(rows,active,strict=True)]
    years={str(y):st.mean(v for r,v in zip(rows,vals,strict=True) if r["date"][:4]==str(y)) for y in sorted({int(r["date"][:4]) for r in rows})}
    n=sum(active)
    return {"mean_per_event":st.mean(vals),"mean_per_trade":sum(vals)/n if n else None,"trades":n,"winning_trades":sum(v>0 for v,a in zip(vals,active,strict=True) if a),"ci95_month_cluster":ci(rows,vals),"year_mean":years},vals
def study(train,test):
    names=[("intercept",0),("shock_type",3),("normalized_volume",6),("absorption",7),("cross_asset",9)]
    out={"train_n":len(train),"validation_n":len(test),"targets":{}}
    for target in ("return","abs_return"):
        models={name:fit(train,k,target) for name,k in names}
        preds={name:[max(0,predict(m,r["x"])) if target=="abs_return" else predict(m,r["x"]) for r in test] for name,m in models.items()}
        losses={name:[(p-r[target])**2 for p,r in zip(pp,test,strict=True)] for name,pp in preds.items()}
        result={"models":models,"mse":{name:st.mean(v) for name,v in losses.items()},"increments":{}}
        for left,right in zip(names[1:-1],names[2:],strict=True):
            a,b=left[0],right[0]
            diff=[x-y for x,y in zip(losses[a],losses[b],strict=True)]
            result["increments"][b]={"vs":a,"relative_mse_improvement":st.mean(diff)/st.mean(losses[a]),"mse_delta_ci_bonferroni":ci(test,diff,.05/6)}
        if target=="return":
            result["economics"]={}
            for cname,c in COSTS.items():
                thresholds=(1+c)/(1-c)-1
                flags={name:[p>thresholds for p in pp] for name,pp in preds.items()}
                flags.update({"momentum":[r["shock"]>0 for r in test],"reversal":[r["shock"]<0 for r in test],"always":[True]*len(test),"cash":[False]*len(test)})
                result["economics"][cname]={name:trade(test,a,c)[0] for name,a in flags.items()}
        out["targets"][target]=result
    return out
def volstats(rows):
    result={}
    for label in ("all","CPI","NFP","FOMC"):
        g=[r for r in rows if label=="all" or r["kind"]==label]
        a=st.mean(r["abs60"] for r in g);b=st.mean(r["control_abs60"] for r in g)
        result[label]={"n":len(g),"mean_abs60":a,"control_mean_abs60":b,"ratio":a/b if b else None,"mean_difference_ci95":ci(g,[r["abs60"]-r["control_abs60"] for r in g]),"mean_volume_ratio":st.mean(r["volume_ratio60"] for r in g)}
    return result
def smoke():
    events=calendar();ctrl=controls(events)
    assert len(ctrl)==128
    assert event_ts(dt.date(2024,1,5),"NFP")%86400==13*3600+1800
    assert event_ts(dt.date(2024,7,5),"NFP")%86400==12*3600+1800
    assert all(c not in {d for d,k in events} for c in ctrl.values())
    assert fit([{"x":[0.],"return":.1},{"x":[1.],"return":.2}],0,"return")["intercept"]==st.mean([.1,.2])
    t=event_ts(dt.date(2024,7,5),"NFP")
    b={t+m*60:(100.,101.,99.,100.,10.) for m in range(-120,125,5)}
    a=features(b,t);b[t+30*60]=(100.,200.,90.,180.,90.)
    assert all(features(b,t)[k]==a[k] for k in ("shock","recovery_ratio","normalized_abs_shock","log_relative_volume"))
    print("R3_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=2:raise ValueError("OUTPUT")
    events=calendar();ctrl=controls(events)
    all_windows=sorted({(p,event_ts(d,k)) for d,k in events for p in PRODUCTS}|{(p,event_ts(ctrl[d,k],k)) for d,k in events for p in PRODUCTS})
    data={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i,(key,bars) in enumerate(zip(all_windows,pool.map(lambda x:fetch(*x),all_windows),strict=True),1):
            data[key]=features(bars,key[1])
            if i%40==0:print("R3_WINDOWS",i,"/",len(all_windows),flush=True)
    report={"scope":"RETROSPECTIVE_NOT_BLIND","manifest_sha256":sha((HERE/"r3_calendar.json").read_bytes()),"protocol_sha256":sha((HERE/"r3_protocol.json").read_bytes()),"code_sha256":sha(Path(__file__).read_bytes()),"unique_windows":len(all_windows),"events":len(events),"requests":len(RECEIPTS),"price_rows":sum(x["rows"] for x in RECEIPTS),"products":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA","limitations":["scheduled not receiver-time actual dissemination; no macro surprise estimates","prior same-weekday controls exclude listed event dates only; other news possible","2023-24 retrospective, not blind; prior FOMC data examined","OHLCV proxy not order book absorption or executable fill","same-day events grouped by calendar month for bootstrap; small sample","raw response bytes not retained; hashes and derived features preserved"]}
    for p,other in (PRODUCTS,PRODUCTS[::-1]):
        rows=[]
        for d,k in events:
            t=event_ts(d,k);a=data[p,t];b=data[other,t];c=data[p,event_ts(ctrl[d,k],k)]
            rows.append({"date":str(d),"kind":k,"time_utc":core.timestamp(t),"control_date":str(ctrl[d,k]),"x":xvec(k,a,b),"control_abs60":c["abs60"],**a})
        train=[r for r in rows if r["date"]<"2023"];test=[r for r in rows if r["date"]>="2023"]
        assert len(train)==len(test)==64
        report["products"][p]={"development_volatility":volstats(train),"validation_volatility":volstats(test),"mechanisms":study(train,test),"rows":rows}
        print("R3_PRODUCT_COMPLETE",p,flush=True)
    report["source_receipts"]=sorted(RECEIPTS,key=lambda r:(r["product"],r["center_utc"]))
    # Save full derived rows and receipts as artifact; separate bounded aggregate for log audit.
    out=Path(sys.argv[1]);out.write_text(json.dumps(report,indent=2,allow_nan=False))
    compact={k:v for k,v in report.items() if k not in ("products","source_receipts")}
    compact["products"]={p:{k:v for k,v in a.items() if k!="rows"} for p,a in report["products"].items()}
    print("R3_REPORT_SHA256="+sha(out.read_bytes()),flush=True)
    print("R3_AGGREGATE="+json.dumps(compact,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
