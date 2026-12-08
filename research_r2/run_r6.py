"""R6 fixed event information persistence. Read-only historical study."""
import datetime as dt, hashlib, json, math, statistics as st, sys, time, threading, urllib.error
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from concurrent.futures import ThreadPoolExecutor
import run_r3 as r3
from run_validation import solve
SHA_R3="7cd397c46425b1cdeb6705a4de995760f66afc4a5b2cf93b384d023d83e4b27e"
SHA_R5="266d072dcd78faba37f4916f4c1b86d31a0f577a823ab89b9b020bc0b28bff2e"
DAY=86400; HOUR=3600; HORIZONS=(4,24,72)
START=dt.date(2020,12,1); END=dt.date(2025,1,1)
LOCK=threading.Lock(); NEXT=0.; RECEIPTS=[]
def sha(b):return hashlib.sha256(b).hexdigest()
def stamp(t):return dt.datetime.fromtimestamp(t,dt.UTC)
def event_time(r):return int(dt.datetime.fromisoformat(r["time_utc"]).timestamp())
def entry(t):return ((t+1800+3599)//3600)*3600
def bounds(t):
    y=stamp(t).year
    return r3.core.epoch(dt.date(2021 if y<=2022 else 2023,1,1)),r3.core.epoch(dt.date(2023 if y<=2022 else 2025,1,1))
def select(rows):
    out=[]; last=-1
    for r in sorted(rows,key=lambda x:event_time(x)):
        t=event_time(r);lo,hi=bounds(t);a=entry(t)
        if a<last or a+72*HOUR>=hi:continue
        out.append(r);last=a+72*HOUR
    return out
def controls(rows,selected):
    all_t=[event_time(r) for r in rows];used=[];out={}
    for r in selected:
        t=event_time(r);lo,hi=bounds(t);d=dt.date.fromisoformat(r["date"])
        for lag in (7,14,21,28):
            c=r3.event_ts(d-dt.timedelta(days=lag),r["kind"]);a=entry(c);b=a+72*HOUR
            if c-2*HOUR<lo or b>=hi:continue
            if any(c-2*HOUR<=v<=b for v in all_t):continue
            if any(a<y and x<b for x,y in used):continue
            out[(r["date"],r["kind"])]=a;used.append((a,b));break
    return out
def fetch(key):
    global NEXT
    p,lo,hi,step=key
    if p not in r3.PRODUCTS or not r3.core.epoch(START)<=lo<hi<=r3.core.epoch(END) or (hi-lo)//step>250:raise ValueError("SCOPE")
    q=urlencode({"start":r3.core.timestamp(lo),"end":r3.core.timestamp(hi-1),"granularity":step})
    url="https://api.exchange.coinbase.com/products/"+p+"/candles?"+q
    for i in range(3):
        with LOCK:
            time.sleep(max(0,NEXT-time.monotonic()));NEXT=time.monotonic()+.17
        try:
            with urlopen(Request(url,headers={"User-Agent":"R6-research/1.0","Accept":"application/json"}),timeout=25) as res:
                if res.status!=200 or res.geturl()!=url:raise ValueError("HTTP_REDIRECT")
                raw=res.read(2_000_001)
            break
        except urllib.error.HTTPError as e:
            if i==2 or e.code not in (429,500,502,503,504):raise
            time.sleep(2**i)
        except urllib.error.URLError:
            if i==2:raise
            time.sleep(2**i)
    if len(raw)>2_000_000:raise ValueError("SIZE")
    b=r3.core.decode(json.loads(raw),lo,hi,step)
    with LOCK:RECEIPTS.append({"product":p,"url":url,"start":lo,"end":hi,"step":step,"sha256":sha(raw),"rows":len(b),"retrieved_at":dt.datetime.now(dt.UTC).isoformat()})
    return key,b
def daily_keys(p):
    lo=r3.core.epoch(START);hi=r3.core.epoch(END)
    while lo<hi:
        end=min(lo+250*DAY,hi);yield p,lo,end,DAY;lo=end
def outcome(b,a,h):
    op=b[a][0];ex=b[a+h*HOUR][0]
    return ex/op-1
def stats(rs,values):
    return {"n":len(values),"mean":st.mean(values),"median":st.median(values),"positive_fraction":sum(x>0 for x in values)/len(values),"ci95_month_cluster":r3.ci(rs,values)}
def models(train,test):
    names=[("intercept",0),("price_event",6),("trend_interaction",8)]
    out={}
    for target in ("return","abs_return"):
        m={n:r3.fit(train,k,target) for n,k in names}
        pred={n:[max(0,r3.predict(v,r["x"])) if target=="abs_return" else r3.predict(v,r["x"]) for r in test] for n,v in m.items()}
        losses={n:[(p-r[target])**2 for p,r in zip(v,test,strict=True)] for n,v in pred.items()}
        diff=[a-b for a,b in zip(losses["price_event"],losses["trend_interaction"],strict=True)]
        z={"models":m,"mse":{n:st.mean(v) for n,v in losses.items()},"trend_increment_relative":st.mean(diff)/st.mean(losses["price_event"]),"trend_increment_adjusted_ci":r3.ci(test,diff,.05/2)}
        if target=="return":
            z["economics"]={}
            for label,c in r3.COSTS.items():
                flags={n:[p>(1+c)/(1-c)-1 for p in v] for n,v in pred.items()}
                flags.update({"momentum":[r["shock"]>0 for r in test],"reversal":[r["shock"]<0 for r in test],"always":[True]*len(test),"cash":[False]*len(test)})
                econ={};nets={}
                for n,v in flags.items():
                    econ[n],nets[n]=r3.trade(test,v,c)
                    econ[n]["cumulative_nonoverlap_net"]=math.prod(1+x for x in nets[n])-1
                delta=[b-a for a,b in zip(nets["price_event"],nets["trend_interaction"],strict=True)]
                econ["trend_interaction"]["increment_vs_price"]=st.mean(delta)
                econ["trend_interaction"]["increment_ci95"]=r3.ci(test,delta)
                z["economics"][label]=econ
        out[target]=z
    return out
def smoke():
    t=r3.event_ts(dt.date(2024,6,12),"CPI")
    assert entry(t)==t+1800
    t=r3.event_ts(dt.date(2024,6,12),"FOMC")
    assert entry(t)==t+3600
    b={0:(100,100,100,100,0),4*HOUR:(110,110,110,110,0)}
    assert math.isclose(outcome(b,0,4),.1)
    assert entry(t)>t+1500
    print("R6_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=4:raise ValueError("ARGS")
    raw=Path(sys.argv[1]).read_bytes();macro_raw=Path(sys.argv[2]).read_bytes()
    if sha(raw)!=SHA_R3 or sha(macro_raw)!=SHA_R5:raise ValueError("INPUT_SHA")
    prior=json.loads(raw);macro=json.loads(macro_raw)
    all_rows={p:prior["products"][p]["rows"] for p in r3.PRODUCTS}
    if any(len(v)!=128 for v in all_rows.values()):raise ValueError("SCOPE")
    ids=lambda rs:[(r["date"],r["kind"],r["time_utc"]) for r in rs]
    if ids(all_rows["BTC-USD"])!=ids(all_rows["ETH-USD"]):raise ValueError("PAIR")
    sel=select(all_rows["BTC-USD"]);selected={(r["date"],r["kind"]) for r in sel}
    ctrl=controls(all_rows["BTC-USD"],sel)
    ntrain=sum(r["date"]<"2023" for r in sel);nval=len(sel)-ntrain
    if min(ntrain,nval)<45:raise ValueError("COVERAGE")
    keys=set()
    for p in r3.PRODUCTS:
        keys.update(daily_keys(p))
        for a in {entry(event_time(r)) for r in sel}|set(ctrl.values()):
            keys.add((p,a,a+73*HOUR,HOUR))
    data={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i,(k,b) in enumerate(pool.map(fetch,sorted(keys)),1):
            data[k]=b
            if i%40==0:print("R6_WINDOWS",i,len(keys),flush=True)
    report={"scope":"RETROSPECTIVE_NOT_BLIND","code_sha256":sha(Path(__file__).read_bytes()),"protocol_sha256":sha(Path(__file__).with_name("r6_protocol.json").read_bytes()),"r3_sha256":SHA_R3,"r5_sha256":SHA_R5,"events_original":128,"selected_events":len(sel),"train":ntrain,"validation":nval,"matched_controls":len(ctrl),"requests":len(RECEIPTS),"price_rows":sum(x["rows"] for x in RECEIPTS),"products":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA","limitations":["same historical validation reused, not blind","scheduled event and historical feature availability not independently attested","hourly open proxy, no spread/depth measurements; costs hypothetical","72h overlap exclusions depend only on fixed event schedule, may change event composition","matched controls exclude only listed releases; other news and different market regimes possible","4h/72h diagnostics only; no post-hoc horizon promotion","macro association descriptive, sparse FOMC sample; no causal identification","raw response bytes not retained"]}
    joined={}
    for p in r3.PRODUCTS:
        daily={}
        for k in daily_keys(p):daily.update(data[k])
        macro_by_date={r["date"]:r for r in macro["joined_rows"][p]}
        rs=[]
        for row in all_rows[p]:
            key=(row["date"],row["kind"])
            if key not in selected:continue
            t=event_time(row);a=entry(t);day=r3.core.epoch(dt.date.fromisoformat(row["date"]))
            trend=math.log(daily[day-DAY][3]/daily[day-31*DAY][3])
            # Pre-event 30-day return, using only completed daily bars.
            b=data[p,a,a+73*HOUR,HOUR]
            rets={str(h):outcome(b,a,h) for h in HORIZONS}
            ca=ctrl.get(key);control={str(h):outcome(data[p,ca,ca+73*HOUR,HOUR],ca,h) for h in HORIZONS} if ca is not None else None
            m=macro_by_date.get(row["date"]) if row["kind"]=="FOMC" else None
            rs.append({**row,"x":row["x"][:6]+[trend,trend*row["shock"]],"trend":trend,"regime":"up" if trend>=math.log(1.1) else "down" if trend<=math.log(.9) else "sideways","entry_ts":a,"returns":rets,"control_entry_ts":ca,"control_returns":control,"return":rets["24"],"abs_return":abs(rets["24"]),"macro":{k:m[k] for k in ("rate","stock","shock_class")} if m else None})
        train=[r for r in rs if r["date"]<"2023"];test=[r for r in rs if r["date"]>="2023"]
        z={"horizons":{},"models_24h":models(train,test)}
        for label,part in (("development",train),("validation",test)):
            z["horizons"][label]={}
            for h in HORIZONS:
                k=str(h);v=[r["returns"][k] for r in part];g=[r for r in part if r["control_returns"] is not None]
                follow=[math.copysign(1,r["shock"])*r["returns"][k] for r in part]
                m=[r for r in part if r["macro"] is not None]
                info={"gross":stats(part,v),"signed_followthrough":stats(part,follow),"mean_absolute_event":st.mean(abs(x) for x in v),"matched_n":len(g),"matched_abs_delta":stats(g,[abs(r["returns"][k])-abs(r["control_returns"][k]) for r in g]) if g else None,"regime":{},"macro_fomc":{"n":len(m),"rate_corr":st.correlation([r["macro"]["rate"] for r in m],[r["returns"][k] for r in m]) if len(m)>2 else None,"equity_corr":st.correlation([r["macro"]["stock"] for r in m],[r["returns"][k] for r in m]) if len(m)>2 else None}}
                for regime in ("up","sideways","down"):
                    group=[r for r in part if r["regime"]==regime]
                    info["regime"][regime]={"n":len(group),"mean_signed_followthrough":st.mean(math.copysign(1,r["shock"])*r["returns"][k] for r in group) if group else None}
                z["horizons"][label][k]=info
        report["products"][p]=z;joined[p]=rs
    full={**report,"joined_rows":joined,"source_receipts":RECEIPTS}
    out=Path(sys.argv[3]);out.write_text(json.dumps(full,indent=2,allow_nan=False))
    print("R6_REPORT_SHA256="+sha(out.read_bytes()),flush=True)
    print("R6_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
