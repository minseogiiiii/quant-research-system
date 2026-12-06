"""Development-only event/regime study. No orders, no OOS price access."""
import datetime as dt
import hashlib
import json
import math
import statistics as st
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

UTC=dt.UTC
ET=ZoneInfo("America/New_York")
DAY=86400
START=dt.date(2020,1,1)
END=dt.date(2023,1,1)
EVENTS=tuple(dt.date.fromisoformat(x) for x in (
    "2021-01-27","2021-03-17","2021-04-28","2021-06-16","2021-07-28","2021-09-22","2021-11-03","2021-12-15",
    "2022-01-26","2022-03-16","2022-05-04","2022-06-15","2022-07-27","2022-09-21","2022-11-02","2022-12-14"))
PRODUCTS=("BTC-USD","ETH-USD")
RECEIPTS=[]
def epoch(d):
    return int(dt.datetime.combine(d,dt.time(),UTC).timestamp())
def timestamp(t):
    return dt.datetime.fromtimestamp(t,UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
def sha(b):
    return hashlib.sha256(b).hexdigest()
def fetch(url,cap=2_000_000):
    with urlopen(Request(url,headers={"User-Agent":"R2-research/1.0","Accept":"application/json"}),timeout=25) as res:
        if res.status!=200 or res.geturl()!=url:
            raise ValueError("HTTP_OR_REDIRECT")
        raw=res.read(cap+1)
    if len(raw)>cap:
        raise ValueError("BYTE_LIMIT")
    RECEIPTS.append({"url":url,"bytes":len(raw),"sha256":sha(raw)})
    time.sleep(.20)
    return json.loads(raw)
def decode(rows,lo,hi,step):
    if type(rows)!=list or len(rows)>300:
        raise ValueError("RESPONSE_SCHEMA")
    accepted={}
    for row in rows:
        if type(row)!=list or len(row)!=6 or type(row[0])!=int:
            raise ValueError("ROW_SCHEMA")
        t,l,h,o,c,v=row
        if t%step or not all(type(x) in (float,int) and math.isfinite(x) for x in (l,h,o,c,v)) or not 0<l<=min(o,c)<=max(o,c)<=h or v<0:
            raise ValueError("ROW_VALUE")
        if t>=hi:
            raise ValueError("POST_END")
        if t<lo:
            continue
        if t in accepted:
            raise ValueError("DUPLICATE")
        accepted[t]=(o,h,l,c,v)
    if sorted(accepted)!=list(range(lo,hi,step)):
        raise ValueError("MISSING_BAR")
    return accepted
def candles(p,lo,hi,step):
    if p not in PRODUCTS or not epoch(START)<=lo<hi<=epoch(END) or (hi-lo)//step>250:
        raise ValueError("SCOPE")
    q=urlencode({"start":timestamp(lo),"end":timestamp(hi-1),"granularity":step})
    return decode(fetch("https://api.exchange.coinbase.com/products/"+p+"/candles?"+q),lo,hi,step)
def daily(p):
    lo=epoch(START)
    out={}
    while lo<epoch(END):
        hi=min(lo+250*DAY,epoch(END))
        out.update(candles(p,lo,hi,DAY))
        lo=hi
    return out
def fng():
    # Endpoint has no historical end parameter. Full response may include later
    # sentiment; discard all out-of-development rows immediately, never report them.
    result=fetch("https://api.alternative.me/fng/?limit=0&format=json",4_000_000)
    data={}
    for row in result["data"]:
        t=int(row["timestamp"])
        if not epoch(START)<=t<epoch(END):
            continue
        v=int(row["value"])
        if not 0<=v<=100 or t in data:
            raise ValueError("FNG_INVALID")
        data[t]=v
    if not data:
        raise ValueError("FNG_EMPTY")
    return data
def fear_asof(data,t):
    # Extra 24h lag beyond observation timestamp, not historical release attestation.
    valid=[k for k in data if t-3*DAY<=k<=t-DAY]
    return data[max(valid)] if valid else None
def fear_bin(x):
    if x is None:return "unknown"
    if x<=25:return "0-25"
    if x<=49:return "26-49"
    if x<=74:return "50-74"
    return "75-100"
def trend(d,t):
    # Prior completed UTC day vs close 30 days earlier; no future labels.
    a,b=t-DAY,t-31*DAY
    if a not in d or b not in d:return "unknown"
    r=d[a][3]/d[b][3]-1
    return "up" if r>=.10 else "down" if r<=-.10 else "sideways"
def summarize(vals):
    return {"n":len(vals),"mean":st.mean(vals) if vals else None,"median":st.median(vals) if vals else None,"positive_fraction":sum(x>0 for x in vals)/len(vals) if vals else None}
def atlas(d,sent):
    groups={}
    for t in sorted(d):
        if t+7*DAY not in d or trend(d,t)=="unknown":
            continue
        # Information before t; next open after 1-day decision lag to avoid same-boundary ambiguity.
        entry=d[t+DAY][0]
        r1=d[t+2*DAY][0]/entry-1
        r6=d[t+7*DAY][0]/entry-1
        for label in ("all","trend:"+trend(d,t),"fear:"+fear_bin(fear_asof(sent,t)),"joint:"+trend(d,t)+"/"+fear_bin(fear_asof(sent,t))):
            g=groups.setdefault(label,{"r1":[],"r6":[]})
            g["r1"].append(r1)
            g["r6"].append(r6)
    return {k:{h:summarize(v) for h,v in g.items()} for k,g in sorted(groups.items())}
def event_time(d):
    return int(dt.datetime.combine(d,dt.time(14),ET).timestamp())
def event(p,date,daily_data,sent):
    t=event_time(date)
    c=candles(p,t-60*60,t+65*60,300)
    def op(m):return c[t+m*60][0]
    pre=op(0)/op(-60)-1
    shock=op(15)/op(0)-1
    post=op(60)/op(20)-1
    full=op(60)/op(0)-1
    prevol=sum(c[t+m*60][4] for m in range(-60,0,5))
    postvol=sum(c[t+m*60][4] for m in range(0,60,5))
    out={"date":str(date),"time_utc":timestamp(t),"pre60":pre,"shock15":shock,"post20_60":post,"full60":full,"volume_ratio":postvol/prevol if prevol else None,"trend":trend(daily_data,epoch(date)),"fear":fear_asof(sent,t)}
    for key,rate in (("base",.0047),("adverse",.0094)):
        net=(1+post)*(1-rate)/(1+rate)-1
        out[key]={"momentum_long_cash":net if shock>0 else 0,"reversal_long_cash":net if shock<0 else 0,"always_long":net,"cash":0}
    return out
def event_report(p,d,sent):
    rows=[]
    for date in EVENTS:
        a=event(p,date,d,sent)
        b=event(p,date-dt.timedelta(days=7),d,sent)
        rows.append({"event":a,"prior_week_control":b})
    def summary(rows):
        return {"abs_60":summarize([abs(x["full60"]) for x in rows]),"signed_60":summarize([x["full60"] for x in rows]),"continuation_fraction":sum(x["shock15"]*x["post20_60"]>0 for x in rows)/len(rows),"volume_ratio":summarize([x["volume_ratio"] for x in rows if x["volume_ratio"] is not None]),"strategies":{c:{s:summarize([x[c][s] for x in rows]) for s in ("momentum_long_cash","reversal_long_cash","always_long","cash")} for c in ("base","adverse")}}
    a=[x["event"] for x in rows];b=[x["prior_week_control"] for x in rows]
    deltas=[abs(x["full60"])-abs(y["full60"]) for x,y in zip(a,b,strict=True)]
    # Paired exact sign randomization is descriptive; exchangeability unproven.
    actual=abs(sum(deltas))
    extreme=0
    for mask in range(1<<len(deltas)):
        val=sum(x if mask>>i&1 else -x for i,x in enumerate(deltas))
        extreme+=int(abs(val)>=actual-1e-15)
    return {"event":summary(a),"control":summary(b),"paired_abs_move_difference":summarize(deltas),"exploratory_sign_randomization_p":extreme/(1<<len(deltas)),"rows":rows}
def smoke():
    t=epoch(START)
    assert decode([[t,1,3,2,2,1]],t,t+DAY,DAY)[t][0]==2
    try:decode([],t,t+DAY,DAY)
    except ValueError:pass
    else:raise AssertionError("missing allowed")
    assert event_time(dt.date(2022,1,26))%DAY==19*3600
    assert event_time(dt.date(2022,7,27))%DAY==18*3600
    assert fear_asof({t:12,t+DAY:99},t+DAY)==12
    assert len(EVENTS)==16
    print("OFFLINE_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=2:raise ValueError("output")
    sentiment_error=None
    try:sent=fng()
    except Exception as exc:
        sent={};sentiment_error=type(exc).__name__
    print("FNG_DEVELOPMENT_ROWS",len(sent),"ERROR",sentiment_error,flush=True)
    report={"scope":"2020-2022 DEVELOPMENT EXPLORATORY ONLY","calendar":"Federal Reserve https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm","event_time_assumption":"scheduled statement 14:00 America/New_York; includes press conference in later window; each exact release time not independently verified","sentiment_source":"Alternative.me Crypto Fear & Greed Index https://alternative.me/crypto/fear-and-greed-index/","sentiment_rows":len(sent),"sentiment_error":sentiment_error,"sentiment_limitation":"full API response can include post-development sentiment; ignored outside date range, no later prices requested; lagged timestamps not attested historical publication","control_limitation":"previous same weekday and local time, other news not excluded","atlas_limitation":"1 and 6 day open-to-open outcomes, 6-day overlaps, no costs, descriptive; not independent","code_sha256":sha(Path(__file__).read_bytes()),"products":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA"}
    for p in PRODUCTS:
        d=daily(p)
        report["products"][p]={"daily_count":len(d),"atlas":atlas(d,sent),"fomc":event_report(p,d,sent)}
        print("PRODUCT_COMPLETE",p,flush=True)
    report["source_receipts"]=RECEIPTS
    with Path(sys.argv[1]).open("x") as f:json.dump(report,f,indent=2,allow_nan=False)
    print("R2_REPORT_SHA256="+sha(Path(sys.argv[1]).read_bytes()),flush=True)
    print("R2_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
