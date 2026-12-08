"""R9 fixed relative value research; spot-only portfolio, no live orders."""
import datetime as dt, hashlib,json,math,statistics as st,sys
from pathlib import Path
import numpy as np
from statsmodels.tsa.stattools import coint,adfuller
import run_r6 as r6
import run_r3 as r3
DAY=86400
R6_SHA="316758726c4a64903bbd077073e0439aced087964230e2d5ec847518907a98b1"
R8B_SHA="56d2851cc6411a56b33c3342b2caa7094f5d1658e2711cad5d6a0e72794448b5"
NAMES=("reversal","momentum","weekly_equal","passive_equal","btc_hold","eth_hold")
def sha(b):return hashlib.sha256(b).hexdigest()
def ep(s):return r3.core.epoch(dt.date.fromisoformat(s))
def day(t):return dt.datetime.fromtimestamp(t,dt.UTC).date()
def ols(x,y):
    x=np.asarray(x);y=np.asarray(y)
    if len(x)!=len(y) or len(x)<3 or np.var(x)<=1e-18:raise ValueError("OLS")
    b=float(np.sum((x-x.mean())*(y-y.mean()))/np.sum((x-x.mean())**2))
    a=float(y.mean()-b*x.mean())
    return a,b,y-a-b*x
def feature(daily,t):
    # Monday 00 or event-day 00; last close ends at t, conservative extra day for weekly entry.
    dates=list(range(t-61*DAY,t,DAY))
    if any(k not in daily["BTC-USD"] or k not in daily["ETH-USD"] for k in dates):return None
    x=np.diff(np.log([daily["BTC-USD"][k][3] for k in dates]))
    y=np.diff(np.log([daily["ETH-USD"][k][3] for k in dates]))
    a,b,e=ols(x,y);s=float(np.std(e,ddof=1))
    if s<=1e-12:raise ValueError("RESIDUAL_SD")
    return {"alpha_daily":a,"beta":b,"z":float(e[-5:].sum()/(s*math.sqrt(5))),"corr":float(np.corrcoef(x,y)[0,1]),"residual_sd":s}
def weekly(daily):
    out=[]
    for y0,y1 in (("2021-01-01","2023-01-01"),("2023-01-01","2025-01-01")):
        lo,hi=ep(y0),ep(y1)
        for t in range(lo,hi,DAY):
            if day(t).weekday()!=0:continue
            a=t+DAY;b=a+7*DAY
            if b>=hi:continue
            f=feature(daily,t)
            if f is None:continue
            ret={p:daily[p][b][0]/daily[p][a][0]-1 for p in daily}
            out.append({"date":str(day(t)),"decision":t,"entry":a,"exit":b,**f,"btc_return":ret["BTC-USD"],"eth_return":ret["ETH-USD"],"relative_return":ret["ETH-USD"]-ret["BTC-USD"]})
    return out
def diag(daily):
    z={}
    for name,lo,hi in (("development",ep("2021-01-01"),ep("2023-01-01")),("validation",ep("2023-01-01"),ep("2025-01-01"))):
        x=np.log([daily["BTC-USD"][t][3] for t in range(lo,hi,DAY)])
        y=np.log([daily["ETH-USD"][t][3] for t in range(lo,hi,DAY)])
        a,b,e=ols(x,y)
        stat,p,crit=coint(y,x,trend="c",maxlag=5,autolag=None)
        z[name]={"n":len(x),"level_beta":b,"level_intercept":a,"engle_granger_stat":float(stat),"engle_granger_p":float(p),"critical":list(map(float,crit)),"return_corr":float(np.corrcoef(np.diff(x),np.diff(y))[0,1]),"adf_p_levels":{"BTC":float(adfuller(x,maxlag=5,autolag=None)[1]),"ETH":float(adfuller(y,maxlag=5,autolag=None)[1])},"adf_p_returns":{"BTC":float(adfuller(np.diff(x),maxlag=5,autolag=None)[1]),"ETH":float(adfuller(np.diff(y),maxlag=5,autolag=None)[1])}}
    z["level_spread_gate"]=all(z[n]["engle_granger_p"]<.05 for n in ("development","validation"))
    return z
def w(name,r):
    if name in ("weekly_equal","passive_equal"):return .5
    if name=="btc_hold":return 0.
    if name=="eth_hold":return 1.
    rev=1. if r["z"]< -1 else 0. if r["z"]>1 else .5
    return rev if name=="reversal" else 1-rev
def rebalance(B,E,target,c):
    # B/E are mark-to-market notionals; self-financing two-leg transfer.
    V=B+E;k=(1-c)/(1+c)
    if E<target*V:
        s=(target*V-E)/(k+target*c*(1+k))
        q=k*s;B-=s;E+=q
    else:
        s=(E-target*V)/(1-target*c*(1+k))
        q=k*s;E-=s;B+=q
    fee=c*(s+q)
    if min(B,E)<-1e-10 or not math.isclose(B+E,V-fee,rel_tol=1e-11) or not math.isclose(E/(B+E),target,abs_tol=1e-11):raise ValueError("ACCOUNTING")
    return max(B,0.),max(E,0.),s+q,fee
def portfolio(daily,rows,name,c):
    start=rows[0]["entry"];end=rows[-1]["exit"]
    decisions={r["entry"]:r for r in rows}
    weight=w(name,rows[0]);B=(1-weight)/(1+c);E=weight/(1+c)
    fees=c*(B+E);turn=B+E;trades=int(B>0)+int(E>0);eq=[1.];week=[];peak=1.;dd=0.;prev=None;week_start=1.
    # Daily open marks; initial trade fee included first period, liquidation included last.
    for t in range(start,end+DAY,DAY):
        prices=(daily["BTC-USD"][t][0],daily["ETH-USD"][t][0])
        if prev:
            B*=prices[0]/prev[0];E*=prices[1]/prev[1]
        v=B+E;peak=max(peak,v);dd=max(dd,1-v/peak)
        if t>start and (t in decisions or t==end):
            if t==end:
                fees+=c*v;turn+=1.;trades+=int(B>0)+int(E>0);B*=1-c;E*=1-c;v=B+E
            week.append(v/week_start-1);week_start=v
        if t>start and t in decisions and name not in ("passive_equal","btc_hold","eth_hold"):
            V=B+E;B,E,q,f=rebalance(B,E,w(name,decisions[t]),c);fees+=f;turn+=q/V;trades+=2*int(q>1e-10)
        v=B+E;peak=max(peak,v);dd=max(dd,1-v/peak)
        if t>start:eq.append(v)
        prev=prices
    if len(week)!=len(rows):raise ValueError("WEEK_GRID")
    daily_ret=np.diff(eq)/np.asarray(eq[:-1]);sd=float(np.std(daily_ret,ddof=1))
    years={str(y):math.prod(1+r for row,r in zip(rows,week,strict=True) if row["date"].startswith(str(y)))-1 for y in (2023,2024)}
    return {"net_return":eq[-1]-1,"daily_sharpe":float(np.mean(daily_ret)*math.sqrt(365)/sd) if sd else 0.,"daily_open_max_drawdown":dd,"turnover":turn,"fees_initial_equity_units":fees,"trades":trades,"year_returns_by_decision_date":years,"weekly_returns":week}
def evstudy(raw,daily):
    src=json.loads(raw);rs=src["joined_rows"];btc=rs["BTC-USD"];eth=rs["ETH-USD"]
    if len(btc)!=115 or len(eth)!=115:raise ValueError("EVENT_SCOPE")
    out=[]
    for a,b in zip(btc,eth,strict=True):
        if (a["date"],a["kind"],a["entry_ts"])!=(b["date"],b["kind"],b["entry_ts"]):raise ValueError("EVENT_JOIN")
        f=feature(daily,ep(a["date"]))
        if f is None:continue
        shock=b["shock"]-f["beta"]*a["shock"]
        out.append({"date":a["date"],"kind":a["kind"],"beta":f["beta"],"relative_shock":shock,"relative_returns":{h:b["returns"][h]-a["returns"][h] for h in ("4","24","72")}})
    result={}
    for name,part in (("development",[r for r in out if r["date"]<"2023"]),("validation",[r for r in out if r["date"]>="2023"])):
        result[name]={}
        for h in ("4","24","72"):
            v=[math.copysign(1,r["relative_shock"])*r["relative_returns"][h] for r in part]
            result[name][h]={"n":len(v),"mean_signed_followthrough":st.mean(v),"ci95":r3.ci(part,v),"corr":st.correlation([r["relative_shock"] for r in part],[r["relative_returns"][h] for r in part])}
    return result,out
def smoke():
    for target in (0.,.3,1.):
        b,e,q,f=rebalance(.7,.3,target,.0047)
        assert math.isclose(e/(b+e),target,abs_tol=1e-12)
    a,b,e=ols([1,2,3],[3,5,7]);assert abs(b-2)<1e-12
    print("R9_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=4:raise ValueError("ARGS")
    raw=Path(sys.argv[1]).read_bytes();prior=Path(sys.argv[2]).read_bytes()
    if sha(raw)!=R6_SHA or sha(prior)!=R8B_SHA:raise ValueError("INPUT_SHA")
    old=json.loads(prior);daily={}
    for p in r3.PRODUCTS:
        d={}
        for key in r6.daily_keys(p):
            _,b=r6.fetch(key);d.update(b)
        if sorted(d)!=list(range(ep("2020-12-01"),ep("2025-01-01"),DAY)):raise ValueError("GRID")
        for t,o,c in old["derived"][p]["daily_marks"]:
            if not math.isclose(d[t][0],o,abs_tol=1e-12) or not math.isclose(d[t][3],c,abs_tol=1e-12):raise ValueError("R8B_DAILY_PARITY")
        daily[p]=d
    rows=weekly(daily);train=[r for r in rows if r["date"]<"2023"];test=[r for r in rows if r["date"]>="2023"]
    if min(len(train),len(test))<90 or any(a["exit"]!=b["entry"] for a,b in zip(test,test[1:])):raise ValueError("COVERAGE")
    report={"scope":"RETROSPECTIVE_NOT_BLIND","protocol_sha256":sha(Path(__file__).with_name("r9_protocol.json").read_bytes()),"code_sha256":sha(Path(__file__).read_bytes()),"source_input_sha256":[R6_SHA,R8B_SHA],"requests":len(r6.RECEIPTS),"daily_rows":sum(x["rows"] for x in r6.RECEIPTS),"cointegration":diag(daily),"weekly":{},"portfolio":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA","limitations":["same 2023-24 historical validation reused, not blind","daily open fills hypothetical; costs not measured; no borrow/funding or short execution","cointegration test assumes I(1); p-values not structural break tests; no level spread traded","weekly strategy fully invested, not market neutral; no cash interest","event association descriptive; shock measured using initial overlapping information, not causal","raw response bytes not retained; derived daily values and hashes retained"]}
    for name,part in (("development",train),("validation",test)):
        vals=[-math.copysign(1,r["z"])*r["relative_return"] for r in part]
        report["weekly"][name]={"n":len(part),"beta_min":min(r["beta"] for r in part),"beta_median":st.median(r["beta"] for r in part),"beta_max":max(r["beta"] for r in part),"median_correlation":st.median(r["corr"] for r in part),"relative_signal_corr":st.correlation([r["z"] for r in part],[r["relative_return"] for r in part]),"signed_reversal_mean":st.mean(vals),"signed_reversal_adjusted_ci":r3.ci(part,vals,.025),"year_mean":{str(y):st.mean(v for r,v in zip(part,vals,strict=True) if r["date"].startswith(str(y))) for y in sorted({day(r["decision"]).year for r in part})},"extreme_signals":sum(abs(r["z"])>1 for r in part)}
    for label,c in (("zero",0.),("base",.0047),("adverse",.0094)):
        z={n:portfolio(daily,test,n,c) for n in NAMES}
        delta=[a-b for a,b in zip(z["reversal"]["weekly_returns"],z["weekly_equal"]["weekly_returns"],strict=True)]
        report["portfolio"][label]={"strategies":{n:{k:v for k,v in m.items() if k!="weekly_returns"} for n,m in z.items()},"reversal_vs_equal_weekly_mean":st.mean(delta),"adjusted_ci":r3.ci(test,delta,.025),"year_mean_delta":{str(y):st.mean(v for row,v in zip(test,delta,strict=True) if row["date"].startswith(str(y))) for y in (2023,2024)}}
    report["event"],eventrows=evstudy(raw,daily)
    out=Path(sys.argv[3]);out.write_text(json.dumps({**report,"weekly_rows":rows,"event_rows":eventrows,"daily_marks":{p:[[t,*v] for t,v in sorted(d.items())] for p,d in daily.items()},"source_receipts":r6.RECEIPTS},indent=2,allow_nan=False))
    print("R9_REPORT_SHA256="+sha(out.read_bytes()),flush=True)
    print("R9_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
