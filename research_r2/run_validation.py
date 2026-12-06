"""Fixed R2 retrospective validation; no 2025+ market price requests, no trades."""
import datetime as dt
import hashlib
import json
import math
import random
import statistics as st
import sys
from pathlib import Path
import run_event_regime as core

END=dt.date(2025,1,1)
SPLIT=dt.date(2023,1,1)
EVENTS=tuple(dt.date.fromisoformat(x) for x in (
"2023-02-01","2023-03-22","2023-05-03","2023-06-14","2023-07-26","2023-09-20","2023-11-01","2023-12-13",
"2024-01-31","2024-03-20","2024-05-01","2024-06-12","2024-07-31","2024-09-18","2024-11-07","2024-12-18"))
DAY=core.DAY
COSTS={"base":.0047,"adverse":.0094}
def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def stats(x):
    return {"n":len(x),"mean":st.mean(x),"median":st.median(x),"positive_fraction":sum(v>0 for v in x)/len(x)}
def event_audit(rows):
    a=[x["event"] for x in rows]; b=[x["prior_week_control"] for x in rows]
    out={}
    for c,rate in COSTS.items():
        for x in a+b:
            expected=(1+x["post20_60"])*(1-rate)/(1+rate)-1 if x["shock15"]<0 else 0
            if not math.isclose(expected,x[c]["reversal_long_cash"],abs_tol=1e-13):
                raise ValueError("EVENT_ACCOUNTING")
        vals=[x[c]["reversal_long_cash"] for x in a]
        trades=[v for x,v in zip(a,vals,strict=True) if x["shock15"]<0]
        out[c]={"per_event":stats(vals),"trades":len(trades),"per_trade":stats(trades) if trades else None,"mean_excluding_best":(sum(vals)-max(vals))/(len(vals)-1),"mean_minus_control":st.mean(v-y[c]["reversal_long_cash"] for v,y in zip(vals,b,strict=True)),"year_mean":{str(y):st.mean(v for x,v in zip(a,vals,strict=True) if x["date"].startswith(str(y))) for y in sorted({int(x["date"][:4]) for x in a})}}
    return out
def weeks(d,sent):
    out=[]
    for t in sorted(d):
        if dt.datetime.fromtimestamp(t,core.UTC).weekday()!=0 or any(t+j*DAY not in d for j in range(-31,9)):
            continue
        v=core.fear_asof(sent,t)
        if v is None:
            continue
        close=lambda j:d[t+j*DAY][3]
        r7=math.log(close(-1)/close(-8))
        r30=math.log(close(-1)/close(-31))
        vol=st.stdev(math.log(close(j)/close(j-1)) for j in range(-20,0))*math.sqrt(365)
        # Monday 00:00 decision, Tuesday 00:00 entry, following Tuesday exit.
        ret=d[t+8*DAY][0]/d[t+DAY][0]-1
        out.append({"t":t,"exit":t+8*DAY,"x":[r7,r30,vol,v/100],"y":ret})
    return out
def solve(a,b):
    m=[list(r)+[v] for r,v in zip(a,b,strict=True)]
    n=len(m)
    for i in range(n):
        k=max(range(i,n),key=lambda j:abs(m[j][i]))
        m[i],m[k]=m[k],m[i]
        pivot=m[i][i]
        if abs(pivot)<1e-12:raise ValueError("SINGULAR")
        m[i]=[v/pivot for v in m[i]]
        for j in range(n):
            if j!=i:
                f=m[j][i]
                m[j]=[x-f*y for x,y in zip(m[j],m[i],strict=True)]
    return [r[-1] for r in m]
def fit(train,k):
    means=[st.mean(r["x"][j] for r in train) for j in range(k)]
    sd=[st.stdev(r["x"][j] for r in train) for j in range(k)]
    if min(sd)<=0:raise ValueError("CONSTANT")
    y=st.mean(r["y"] for r in train)
    xs=[[(r["x"][j]-means[j])/sd[j] for j in range(k)] for r in train]
    n=len(xs)
    a=[[sum(x[i]*x[j] for x in xs)/n+(.1 if i==j else 0) for j in range(k)] for i in range(k)]
    b=[sum(x[i]*(r["y"]-y) for x,r in zip(xs,train,strict=True))/n for i in range(k)]
    return {"mean":means,"sd":sd,"intercept":y,"coef":solve(a,b)}
def pred(m,x):
    return m["intercept"]+sum(c*(v-a)/s for c,v,a,s in zip(m["coef"],x[:len(m["coef"])],m["mean"],m["sd"],strict=True))
def ci(v):
    rng=random.Random(20261206)
    n=len(v); draws=[]
    for _ in range(10000):
        out=[]
        while len(out)<n:
            i=rng.randrange(n-3);out.extend(v[i:i+4])
        draws.append(st.mean(out[:n]))
    draws.sort()
    return [draws[249],draws[9749]]
def score(rows,predict,c):
    gross=[r["y"] for r in rows]
    active=[p>(1+c)/(1-c)-1 for p in predict]
    net=[(1+y)*(1-c)/(1+c)-1 if a else 0 for a,y in zip(active,gross,strict=True)]
    eq=1.;peak=1.;dd=0
    for x in net:
        eq*=1+x;peak=max(peak,eq);dd=max(dd,1-eq/peak)
    return {"mean_weekly_net":st.mean(net),"cumulative_net":eq-1,"max_weekly_drawdown":dd,"trade_weeks":sum(active),"n":len(net)},net
def sentiment_study(train,test):
    # No validation-dependent scaling, fit, thresholds or model selection.
    models={"price":fit(train,3),"price_fear":fit(train,4)}
    frozen=digest(models)
    mean=st.mean(r["y"] for r in train)
    predictions={k:[pred(m,r["x"]) for r in test] for k,m in models.items()}
    predictions["train_mean"]=[mean]*len(test)
    y=[r["y"] for r in test]
    losses={k:[(a-b)**2 for a,b in zip(p,y,strict=True)] for k,p in predictions.items()}
    diff=[a-b for a,b in zip(losses["price"],losses["price_fear"],strict=True)]
    out={"train_n":len(train),"validation_n":len(test),"models":models,"model_sha256":frozen,"mse":{k:st.mean(v) for k,v in losses.items()},"mse_improvement_price_minus_fear":st.mean(diff),"mse_improvement_ci_4week_block":ci(diff),"forecast_relative_mse_improvement":st.mean(diff)/st.mean(losses["price"]),"scenarios":{}}
    for name,c in COSTS.items():
        p,x=score(test,predictions["price"],c); f,z=score(test,predictions["price_fear"],c)
        hold,_=score(test,[1.]*len(test),c)
        out["scenarios"][name]={"price":p,"price_fear":f,"always_long_weekly_roundtrip":hold,"cash":0,"incremental_mean_weekly_net":st.mean(b-a for a,b in zip(x,z,strict=True)),"incremental_ci_4week_block":ci([b-a for a,b in zip(x,z,strict=True)])}
    if digest(models)!=frozen:raise ValueError("MODEL_CHANGED")
    return out
def source_partition(p,start,end):
    # core.candles has an explicit absolute bound. Preserve original 2020-22 chunk grid.
    out={};lo=core.epoch(start);last=core.epoch(end)
    while lo<last:
        hi=min(lo+250*DAY,last);out.update(core.candles(p,lo,hi,DAY));lo=hi
    return out
def smoke():
    core.smoke()
    assert len(EVENTS)==16 and len(set(EVENTS))==16
    assert core.event_time(EVENTS[0])%DAY==19*3600
    assert core.event_time(EVENTS[1])%DAY==18*3600
    assert solve([[2.,0.],[0.,4.]],[4.,8.])==[2.,2.]
    assert score([{"y":.01}],[0.],.0047)[0]["trade_weeks"]==0
    assert score([{"y":.01}],[.02],.0047)[0]["trade_weeks"]==1
    print("R2_VALIDATION_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=2:raise ValueError("output")
    core.END=END
    sent=core.fng()
    # The original exact-count gate rejected before any price request.
    # No interpolation: use only the existing bounded lag rule and require 95% date coverage in each partition.
    present={dt.datetime.fromtimestamp(t,core.UTC).date() for t in sent}
    expected={core.START+dt.timedelta(days=i) for i in range((END-core.START).days)}
    if len(present)!=len(sent) or not present<=expected:raise ValueError("FNG_DATE_SCHEMA")
    missing=sorted(str(x) for x in expected-present)
    coverage={str(y):sum(x.year==y for x in present)/sum(x.year==y for x in expected) for y in range(2020,2025)}
    print("FNG_COVERAGE",len(sent),json.dumps(coverage),json.dumps(missing),flush=True)
    if min(coverage.values())<.95:raise ValueError("FNG_COVERAGE")
    prior=json.loads(Path(__file__).with_name("evidence").joinpath("r2_development_20261206.json").read_text())
    report={"scope":"RETROSPECTIVE_VALIDATION_2023_2024_NOT_BLIND","primary_event":"ETH reversal after negative initial 15m; unchanged entry +20m exit +60m","primary_sentiment":"BTC incremental predictive value vs price-only ridge; ETH secondary correlated replication","calendar":"https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm","exact_statement_times":"All 16 official statement HTML pages confirmed 14:00 ET before market requests","sentiment_source":"Alternative.me Crypto Fear & Greed Index https://alternative.me/crypto/fear-and-greed-index/","limitations":["full FNG response includes later sentiment; filtered before analysis; no 2025+ prices requested","historical FNG publication and revisions not attested","candle opens approximate fills; costs assumed","previous week controls can contain other events","event sample small; validation not proven previously unseen","weekly strategy force exits and reenters each active week; conservative benchmark identical execution","raw bytes not retained"],"code_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"products":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA"}
    report["fng_coverage"]={"rows":len(sent),"by_year":coverage,"missing_dates":missing,"policy":"at least 95% per year; no interpolation; existing 24-72h lag rule"}
    for p in core.PRODUCTS:
        old=prior["report"]["products"][p]["fomc"]
        audit=event_audit(old["rows"])
        for c in COSTS:
            if not math.isclose(audit[c]["per_event"]["mean"],old["event"]["strategies"][c]["reversal_long_cash"]["mean"],abs_tol=1e-13):raise ValueError("OLD_SUMMARY")
        d=source_partition(p,core.START,SPLIT)
        d.update(source_partition(p,SPLIT,END))
        if len(d)!=1827:raise ValueError("DAILY_COVERAGE")
        # Reproduce original development atlas counts/means using the identical observed subset.
        original=core.atlas({t:b for t,b in d.items() if t<core.epoch(SPLIT)},sent)
        old_atlas=prior["report"]["products"][p]["atlas"]
        for k in old_atlas:
            for h in ("r1","r6"):
                if original[k][h]["n"]!=old_atlas[k][h]["n"] or not math.isclose(original[k][h]["mean"],old_atlas[k][h]["mean"],abs_tol=1e-12):raise ValueError("DEVELOPMENT_REPLAY_MISMATCH")
        w=weeks(d,sent);split=core.epoch(SPLIT)
        train=[x for x in w if x["exit"]<split]
        test=[x for x in w if x["t"]>=split]
        if len(train)<140 or len(test)<95:raise ValueError("WEEK_COVERAGE")
        core.EVENTS=EVENTS
        ev=core.event_report(p,d,sent)
        report["products"][p]={"development_event_audit":audit,"development_atlas_reproduced":True,"validation_event":ev,"validation_event_audit":event_audit(ev["rows"]),"sentiment":sentiment_study(train,test)}
        print("VALIDATION_PRODUCT_COMPLETE",p,flush=True)
    report["source_receipts"]=core.RECEIPTS
    with Path(sys.argv[1]).open("x") as f:json.dump(report,f,indent=2,allow_nan=False)
    print("R2V_REPORT_SHA256="+hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest(),flush=True)
    print("R2V_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
