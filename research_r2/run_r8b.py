"""R8B sequential calibration and costed spot overlay; read-only historical."""
import datetime as dt, hashlib,json,math,statistics as st,sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import run_r8 as old
import run_r3 as r3
import run_r6 as r6
NAMES=("rolling","calendar","prevol","adaptive_calendar","adaptive_prevol")
DAY=86400
def sigma(b,t):
    # close at t-10min ends t-5min; leave one full bar before event entry.
    a=[math.log(b[t+m*60][3]/b[t+(m-5)*60][3]) for m in range(-115,-5,5)]
    return max(st.stdev(a)*math.sqrt(3),1e-6)
def clip(v,lo=.1,hi=4.):return min(hi,max(lo,v))
def event_features(p,r):
    t=old.ts(r);b=r3.fetch(p,t)
    actual=b[t+3600][0]/b[t][0]-1
    if not math.isclose(abs(actual),r["abs60"],abs_tol=1e-12):raise ValueError("R3_PRICE_PARITY")
    return {**r,"pre_sigma15":sigma(b,t),"entry_price":b[t][0],"exit_price":b[t+3600][0],"y":actual*actual,"signed_return":actual,"t":t}
def sequential(train,test):
    m=old.fit(train)
    def frozen(r):
        f=old.forecasts(m,r)
        return f["calendar"][0],f["prevol"][0]
    # In-sample seed only; no validation fitting beyond completed event outcomes.
    hist=[(r["y"],*frozen(r)) for r in train]
    out=[]
    for r in test:
        a,b=frozen(r);tail=hist[-12:]
        v={"rolling":max(st.mean(z[0] for z in tail),1e-12),"calendar":a,"prevol":b,
           "adaptive_calendar":a*clip((4+sum(z[0]/z[1] for z in tail))/(4+len(tail))),
           "adaptive_prevol":b*clip((4+sum(z[0]/z[2] for z in tail))/(4+len(tail)))}
        out.append({**r,"forecast":v})
        hist.append((r["y"],a,b))
    return out
def risk(rows):
    z={"models":{},"comparisons":{}}
    loss={}
    for n in NAMES:
        y=[r["y"] for r in rows];v=[r["forecast"][n] for r in rows]
        l=[old.qlike(a,b) for a,b in zip(y,v,strict=True)];loss[n]=l
        z["models"][n]={"qlike":st.mean(l),"calibration_actual_forecast":sum(y)/sum(v),"variance_mse":st.mean((a-b)**2 for a,b in zip(y,v,strict=True))}
    for n in ("prevol","rolling","adaptive_calendar"):
        d=[a-b for a,b in zip(loss[n],loss["adaptive_prevol"],strict=True)]
        yr={str(y):st.mean(v for r,v in zip(rows,d,strict=True) if r["date"].startswith(str(y))) for y in (2023,2024)}
        ci=r3.ci(rows,d,.025 if n!="adaptive_calendar" else .05)
        z["comparisons"][n]={"mean_qlike_gain":st.mean(d),"ci":ci,"year_gain":yr,"primary":n!="adaptive_calendar","gate":ci[0]>0 and min(yr.values())>0}
    return z
def rebalance(cash,units,p,w,c):
    value=cash+units*p;h=units*p
    if not 0<=w<=1 or value<=0:raise ValueError("PORTFOLIO")
    if h>w*value:
        q=(h-w*value)/(1-w*c);cash+=q*(1-c);units-=q/p
    else:
        q=(w*value-h)/(1+w*c);cash-=q*(1+c);units+=q/p
    if cash< -1e-10 or units< -1e-10:raise ValueError("NEGATIVE_BALANCE")
    cash=max(cash,0.);units=max(units,0.)
    if not math.isclose(units*p/(cash+units*p),w,abs_tol=1e-11):raise ValueError("TARGET")
    if not math.isclose(cash+units*p,value-c*q,rel_tol=1e-12):raise ValueError("ACCOUNTING")
    return cash,units,q,c*q
def portfolio(rows,daily,name,c):
    start=r3.core.epoch(dt.date(2023,1,1));end=r3.core.epoch(dt.date(2025,1,1))
    days=sorted(daily)
    if days!=list(range(start,end,DAY)):raise ValueError("DAILY_GRID")
    marks={t:{"p":daily[t][0],"day":True} for t in days}
    marks[end]={"p":daily[end-DAY][3],"day":True,"target":0.}
    marks[start]["target"]=1.
    for r in rows:
        t=r["t"]
        if name=="buy_hold":continue
        w=.5 if name=="fixed_half" else min(1.,.01/math.sqrt(r["forecast"][name]))
        for at,p,target in ((t,r["entry_price"],w),(t+3600,r["exit_price"],1.)):
            if at in marks:raise ValueError("MARK_COLLISION")
            marks[at]={"p":p,"target":target,"day":False}
    cash=1.;units=0.;fees=0.;turn=0.;trades=0;peak=1.;dd=0.;daily_eq={};paths=[]
    for t,row in sorted(marks.items()):
        p=row["p"];v=cash+units*p
        peak=max(peak,v);dd=max(dd,1-v/peak)
        if "target" in row:
            cash,units,q,f=rebalance(cash,units,p,row["target"],c)
            fees+=f;turn+=q/v;trades+=q>1e-10
        v=cash+units*p;peak=max(peak,v);dd=max(dd,1-v/peak)
        if row["day"]:daily_eq[t]=v
        paths.append([t,v])
    # Include entry fee in first day's return; terminal liquidation in final return.
    eq=[1.]+[daily_eq[t] for t in sorted(daily_eq) if t>start]
    ret=[b/a-1 for a,b in zip(eq,eq[1:])]
    sd=st.stdev(ret)
    cut=r3.core.epoch(dt.date(2024,1,1))
    y1=daily_eq[cut]-1;y2=daily_eq[end]/daily_eq[cut]-1
    return {"net_return":eq[-1]-1,"daily_sharpe":math.sqrt(365)*st.mean(ret)/sd if sd else 0.,"max_sampled_drawdown":dd,"daily_vol_annual":sd*math.sqrt(365),"fees_initial_equity_units":fees,"turnover_sum_pretrade_equity":turn,"trades":trades,"year_returns":{"2023":y1,"2024":y2},"event_mean_weight":1. if name=="buy_hold" else .5 if name=="fixed_half" else st.mean(min(1.,.01/math.sqrt(r["forecast"][name])) for r in rows)}
def smoke():
    for w in (0.,.3,1.):
        a,b,q,f=rebalance(.3,.7,1.,w,.0047)
        assert abs(b/(a+b)-w)<1e-11
    a,b,q,f=rebalance(1.,0.,1.,1.,.01)
    a,b,q,f=rebalance(a,b,1.,0.,.01)
    assert math.isclose(a,.99/1.01)
    t=20000
    b={t+m*60:(100.,101.,99.,100.+m/100,1.) for m in range(-120,125,5)}
    s=sigma(b,t);b[t-300]=(100.,200.,90.,180.,1.)
    assert sigma(b,t)==s
    print("R8B_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=3:raise ValueError("ARGS")
    raw=Path(sys.argv[1]).read_bytes()
    if old.sha(raw)!=old.SHA:raise ValueError("R3_DIGEST")
    src=json.loads(raw)
    rows={p:src["products"][p]["rows"] for p in r3.PRODUCTS}
    if any(len(a)!=128 for a in rows.values()):raise ValueError("SCOPE")
    report={"scope":"RETROSPECTIVE_NOT_BLIND","source_sha256":old.SHA,"protocol_sha256":old.sha(Path(__file__).with_name("r8b_protocol.json").read_bytes()),"code_sha256":old.sha(Path(__file__).read_bytes()),"products":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA","limitations":["same 2023-24 validation reused; no blind claim","5m event-open and UTC daily-open proxies; cost assumed, no depth/spread validation","event timing scheduled, no actual receiver timestamps","sampled drawdown at event edges and daily marks, not full intraday drawdown","cash interest zero; spot only; no real trades","derived data and receipts only; original source bytes not retained"]}
    full_rows={}
    for p,rr in rows.items():
        with ThreadPoolExecutor(max_workers=4) as pool:
            a=list(pool.map(lambda r:event_features(p,r),rr))
        a.sort(key=lambda r:r["t"])
        if any(b["t"]-a["t"]<3600 for a,b in zip(a,a[1:])):raise ValueError("OVERLAP")
        train=[r for r in a if r["date"]<"2023"];test=[r for r in a if r["date"]>="2023"]
        test=sequential(train,test)
        daily={};lo=r3.core.epoch(dt.date(2023,1,1));end=r3.core.epoch(dt.date(2025,1,1))
        while lo<end:
            hi=min(lo+250*DAY,end)
            _,b=r6.fetch((p,lo,hi,DAY));daily.update(b);lo=hi
        econ={}
        for label,c in (("zero",0.),("base",.0047),("adverse",.0094)):
            econ[label]={n:portfolio(test,daily,n,c) for n in ("buy_hold","fixed_half",*NAMES)}
        report["products"][p]={"train_n":len(train),"validation_n":len(test),"risk":risk(test),"portfolio":econ}
        full_rows[p]={"train":train,"validation":test,"daily_marks":[[t,v[0],v[3]] for t,v in sorted(daily.items())]}
        print("R8B_PRODUCT_COMPLETE",p,flush=True)
    report["requests"]=len(r3.RECEIPTS)+len(r6.RECEIPTS);report["price_rows"]=sum(r["rows"] for r in r3.RECEIPTS+r6.RECEIPTS)
    out=Path(sys.argv[2]);out.write_text(json.dumps({**report,"derived":full_rows,"source_receipts":r3.RECEIPTS+r6.RECEIPTS},indent=2,allow_nan=False))
    print("R8B_REPORT_SHA256="+old.sha(out.read_bytes()),flush=True)
    print("R8B_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
