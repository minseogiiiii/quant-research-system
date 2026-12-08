"""R8 pre-announcement endpoint risk estimation, not a trading strategy."""
import datetime as dt, hashlib, json, math, statistics as st, sys
from pathlib import Path
import run_r3 as r3
SHA="7cd397c46425b1cdeb6705a4de995760f66afc4a5b2cf93b384d023d83e4b27e"
KINDS=("CPI","NFP","FOMC")
def sha(b):return hashlib.sha256(b).hexdigest()
def ts(row):return int(dt.datetime.fromisoformat(row["time_utc"]).timestamp())
def cts(row):
    return r3.event_ts(dt.date.fromisoformat(row["control_date"]),row["kind"])
def pair_id(r):return (r["date"],r["kind"],r["time_utc"],r["control_date"])
def selected(rows):
    out=[];used=[]
    for r in sorted(rows,key=ts):
        a,b=ts(r),cts(r)
        if (dt.datetime.fromtimestamp(a,dt.UTC).year<2023)!=(dt.datetime.fromtimestamp(b,dt.UTC).year<2023):continue
        if abs(a-b)<3600 or any(abs(t-v)<3600 for t in (a,b) for v in used):continue
        used.extend((a,b));out.append(r)
    return out
def sq(r,control=False):
    v=r["control_abs60"] if control else r["abs60"]
    if not math.isfinite(v) or v<0:raise ValueError("TARGET")
    return v*v
def clip(v):return min(4.,max(.25,v))
def fit(train):
    e=st.mean(sq(r) for r in train);c=st.mean(sq(r,True) for r in train)
    if min(e,c)<=0:raise ValueError("ZERO_VARIANCE")
    model={"pooled":(e+c)/2,"control":c,"type":{}}
    for k in KINDS:
        g=[r for r in train if r["kind"]==k]
        if len(g)<8:raise ValueError("TYPE_COVERAGE")
        v=(sum(sq(r) for r in g)+8*e)/(len(g)+8)
        med=st.median(r["pre_sigma15"] for r in g)
        if med<=0:raise ValueError("SIGMA")
        m=st.mean(clip(r["pre_sigma15"]/med) for r in g)
        model["type"][k]={"variance":v,"prevol_median":med,"mean_multiplier":m,"n":len(g)}
    return model
def forecasts(m,r):
    g=m["type"][r["kind"]]
    return {"pooled":(m["pooled"],m["pooled"]),"calendar":(g["variance"],m["control"]),"prevol":(g["variance"]*clip(r["pre_sigma15"]/g["prevol_median"])/g["mean_multiplier"],m["control"])}
def qlike(y,v):
    if v<=0 or not math.isfinite(v):raise ValueError("FORECAST")
    return math.log(v)+y/v
def quantile(xs,p):
    a=sorted(xs);i=(len(a)-1)*p;j=math.floor(i)
    return a[j]+(i-j)*(a[min(j+1,len(a)-1)]-a[j])
def pinball(y,q,p=.9):return (p if y>=q else p-1)*(y-q)
def score(train,test):
    m=fit(train);names=("pooled","calendar","prevol")
    ptrain={n:[] for n in names};ptest={n:[] for n in names}
    for part,store in ((train,ptrain),(test,ptest)):
        for r in part:
            y=(sq(r),sq(r,True))
            for n,vs in forecasts(m,r).items():store[n].append((y,vs))
    result={"train_n":len(train),"validation_n":len(test),"fit":m,"models":{},"comparisons":{}}
    losses={}
    for n in names:
        rr=ptest[n]
        l=[st.mean(qlike(y,v) for y,v in zip(yy,vv,strict=True)) for yy,vv in rr];losses[n]=l
        q=quantile([math.sqrt(y/v) for yy,vv in ptrain[n] for y,v in zip(yy,vv,strict=True)],.9)
        trweights=[min(1.,math.sqrt(m["control"]/v)) for yy,vv in ptrain[n] for v in vv]
        wref=st.mean(trweights)
        flat=[(y,v) for yy,vv in rr for y,v in zip(yy,vv,strict=True)]
        weights=[min(1.,math.sqrt(m["control"]/v)) for y,v in flat]
        realized=st.mean(weights)
        var=st.mean(y for y,v in flat)
        exposed=st.mean(y*w*w for (y,v),w in zip(flat,weights,strict=True))
        result["models"][n]={"qlike":st.mean(l),"variance_mse":st.mean((y-v)**2 for y,v in flat),"variance_calibration_actual_over_forecast":sum(y for y,v in flat)/sum(v for y,v in flat),"event_calibration":sum(yy[0] for yy,vv in rr)/sum(vv[0] for yy,vv in rr),"control_calibration":sum(yy[1] for yy,vv in rr)/sum(vv[1] for yy,vv in rr),"tail90_development_multiplier":q,"tail90_validation_coverage":st.mean(math.sqrt(y)<=q*math.sqrt(v) for y,v in flat),"tail90_pinball":st.mean(pinball(math.sqrt(y),q*math.sqrt(v)) for y,v in flat),"risk_allocation_proxy":{"development_static_weight":wref,"validation_mean_weight":realized,"exposed_rms":math.sqrt(exposed),"static_development_weight_rms":wref*math.sqrt(var),"same_realized_weight_rms":realized*math.sqrt(var),"relative_squared_risk_vs_same_realized_weight":exposed/(realized*realized*var)-1}}
    for left,right in (("pooled","calendar"),("calendar","prevol")):
        dif=[a-b for a,b in zip(losses[left],losses[right],strict=True)]
        interval=r3.ci(test,dif,.05/2)
        years={str(y):st.mean(v for r,v in zip(test,dif,strict=True) if r["date"].startswith(str(y))) for y in (2023,2024)}
        result["comparisons"][right]={"vs":left,"mean_qlike_improvement":st.mean(dif),"adjusted_ci":interval,"year_improvements":years,"candidate_gate":interval[0]>0 and min(years.values())>0}
    # Type-wise calibration and endpoint risk, no post-hoc selection.
    result["event_types"]={}
    for k in KINDS:
        g=[r for r in test if r["kind"]==k]
        result["event_types"][k]={"n":len(g),"event_rms":math.sqrt(st.mean(sq(r) for r in g)),"control_rms":math.sqrt(st.mean(sq(r,True) for r in g)),"calendar_forecast_rms":math.sqrt(m["type"][k]["variance"])}
    return result
def smoke():
    assert qlike(.01,.01)<qlike(.01,.02)
    assert abs(quantile([0.,1.],.9)-.9)<1e-12
    assert pinball(2.,1.)==.9
    assert clip(.1)==.25 and clip(9.)==4.
    print("R8_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=3:raise ValueError("ARGS")
    raw=Path(sys.argv[1]).read_bytes()
    if sha(raw)!=SHA:raise ValueError("R3_DIGEST")
    src=json.loads(raw)
    if src["execution_authorized"] is not False or src["events"]!=128:raise ValueError("SCOPE")
    all_rows={p:src["products"][p]["rows"] for p in r3.PRODUCTS}
    if [pair_id(r) for r in all_rows["BTC-USD"]]!=[pair_id(r) for r in all_rows["ETH-USD"]]:raise ValueError("PAIR")
    sel=selected(all_rows["BTC-USD"]);keys={pair_id(r) for r in sel}
    report={"scope":"RETROSPECTIVE_RISK_ONLY_NOT_BLIND","source_sha256":SHA,"protocol_sha256":sha(Path(__file__).with_name("r8_protocol.json").read_bytes()),"code_sha256":sha(Path(__file__).read_bytes()),"events_original":128,"unique_pairs":len(sel),"products":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA","limitations":["one-hour endpoint return second moment, not intrahour realized volatility or drawdown","calendar controls exclude only known listed events; no causal claim","prior 2023-24 validation reused, not blind; control and event windows can be correlated","historical candle availability and fills not attested","risk allocation is squared-exposure proxy only, not returns or cost-adjusted backtest","raw source bytes not independently replayed"]}
    for p,rs in all_rows.items():
        a=[r for r in rs if pair_id(r) in keys];train=[r for r in a if r["date"]<"2023"];test=[r for r in a if r["date"]>="2023"]
        if min(len(train),len(test))<45:raise ValueError("COVERAGE")
        report["products"][p]=score(train,test)
    out=Path(sys.argv[2]);out.write_text(json.dumps(report,indent=2,allow_nan=False))
    print("R8_REPORT_SHA256="+sha(out.read_bytes()),flush=True)
    print("R8_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
