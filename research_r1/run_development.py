"""One-shot public historical development study; no live feed/orders/holdout.
Independent compact runner implementing the already proposed R1 spec.
Raw responses stay in the temporary runner; only receipts/aggregates are public.
"""
import datetime as dt
import hashlib
import json
import math
import random
import statistics as st
import sys
import tempfile
import time
from decimal import Decimal as D, localcontext
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

START, END = dt.date(2020, 1, 1), dt.date(2023, 1, 1)
DAY = 86400
PRODUCTS = ("BTC-USD", "ETH-USD")
MAX_BYTES = 2_000_000
INITIAL = D("10000")
def sha(raw):
    return hashlib.sha256(raw).hexdigest()
def epoch(day):
    return int(dt.datetime.combine(day, dt.time(), dt.UTC).timestamp())
def grid(lo, hi):
    return list(range(epoch(lo), epoch(hi), DAY))
def fail_constant(_):
    raise ValueError("NONFINITE_JSON")
def decode(raw, lo, hi):
    if len(raw) > MAX_BYTES:
        raise ValueError("RESPONSE_TOO_LARGE")
    rows = json.loads(raw, parse_float=D, parse_constant=fail_constant)
    if type(rows) is not list or len(rows) > 300:
        raise ValueError("RESPONSE_SCHEMA")
    accepted, before = {}, 0
    for row in rows:
        if type(row) is not list or len(row) != 6 or type(row[0]) is not int:
            raise ValueError("ROW_SCHEMA")
        t, *values = row
        if t % DAY or any(type(x) not in (int,D) for x in values):
            raise ValueError("ROW_TYPE")
        low,high,op,close,vol = map(D, values)
        if not all(x.is_finite() for x in (low,high,op,close,vol)) or not (0<low<=min(op,close)<=max(op,close)<=high and vol>=0):
            raise ValueError("OHLCV")
        if t >= epoch(hi):
            raise ValueError("POST_END")
        if t < epoch(lo):
            before += 1
            continue
        if t in accepted:
            raise ValueError("DUPLICATE")
        accepted[t] = (t,op,high,low,close,vol)
    if sorted(accepted) != grid(lo,hi):
        raise ValueError("MISSING_BAR")
    return [accepted[t] for t in sorted(accepted)],before

def acquire(root):
    data,receipts = {},[]
    for p in PRODUCTS:
        lo, bars = START,[]
        while lo < END:
            hi=min(lo+dt.timedelta(days=250),END)
            q=urlencode({"start":lo.isoformat()+"T00:00:00Z","end":(hi-dt.timedelta(days=1)).isoformat()+"T23:59:59Z","granularity":DAY})
            url="https://api.exchange.coinbase.com/products/"+p+"/candles?"+q
            with urlopen(Request(url,headers={"User-Agent":"R1-research/1.0","Accept":"application/json"}),timeout=30) as response:
                if response.geturl()!=url or response.status!=200:
                    raise ValueError("HTTP_OR_REDIRECT")
                raw=response.read(MAX_BYTES+1)
            received=dt.datetime.now(dt.UTC).isoformat()
            name=f"{p}-{lo}-{hi}.json"
            path=root/name
            path.write_bytes(raw)
            rows,before=decode(raw,lo,hi)
            if sha(path.read_bytes()) != sha(raw):
                raise ValueError("RAW_DIGEST")
            # Independent column projection from the retained exact response.
            audit=json.loads(path.read_bytes(),parse_float=D,parse_constant=fail_constant)
            projected=sorted((r[0],D(r[3]),D(r[2]),D(r[1]),D(r[4]),D(r[5])) for r in audit if epoch(lo)<=r[0]<epoch(hi))
            if projected!=rows:
                raise ValueError("REPLAY_DISAGREEMENT")
            receipts.append({"product":p,"start":str(lo),"end_exclusive":str(hi),"url":url,"retrieved_at_utc":received,"raw_sha256":sha(raw),"raw_bytes":len(raw),"rows":len(rows),"pre_start_rows_discarded":before})
            bars.extend(rows)
            print(f"HTTP_200 {p} {lo} {hi} rows={len(rows)} sha256={sha(raw)}",flush=True)
            lo=hi
            time.sleep(0.4)
        if [b[0] for b in bars] != grid(START,END):
            raise ValueError("PRODUCT_GRID")
        data[p]=bars
    return data,receipts
def rebalance(cash,units,price,w,c):
    v=units*price
    e=cash+v
    delta=w*e-v
    n=delta/(1+w*c) if delta>0 else delta/(1-w*c)
    fee=abs(n)*c
    cash2,units2=cash-n-fee,units+n/price
    tol=max(e,D(1))*D("1e-35")
    if w==1 and abs(cash2)<=tol:
        cash2=D(0)
    if w==0 and abs(units2*price)<=tol:
        units2=D(0)
    if min(cash2,units2)<0 or abs(cash2+units2*price-(e-fee))>tol or abs(units2*price-w*(cash2+units2*price))>tol:
        raise ArithmeticError("ACCOUNTING")
    return cash2,units2,fee,abs(n)
def feature(bars,i):
    return st.stdev(math.log(float(bars[j][4]/bars[j-1][4])) for j in range(i-20,i))*math.sqrt(365)
def fit(bars):
    s=[(i+1,feature(bars,i)) for i in range(21,len(bars)-1) if dt.datetime.fromtimestamp(bars[i][0],dt.UTC).weekday()==0]
    x=sorted(v for _,v in s)
    q,r=divmod(4*(len(x)-1),5)
    threshold=x[q] if not r else x[q]+(x[q+1]-x[q])*r/5
    targets={i:D(int(v<=threshold)) for i,v in s}
    days=sum((n-i)*int(targets[i]) for (i,_),n in zip(s,[j for j,_ in s[1:]]+[len(bars)]))
    exposure=D(days)/D(len(bars)-s[0][0])
    return threshold,exposure,targets
def simulate(bars,start,targets,c):
    cash,units=INITIAL,D(0)
    daily,equity,exposures=[],[INITIAL],[]
    fees,turnover,trades=D(0),D(0),0
    with localcontext() as ctx:
        ctx.prec=40
        for i in range(start,len(bars)):
            _,op,_,_,close,_=bars[i]
            if i in targets:
                pre=cash+units*op
                cash,units,fee,n=rebalance(cash,units,op,targets[i],c)
                fees+=fee
                turnover+=n/pre
                trades+=int(n>0)
            e=cash+units*close
            if e<=0:
                raise ArithmeticError("EQUITY")
            daily.append(float(e/equity[-1]-1))
            equity.append(e)
            exposures.append(float(units*close/e))
        peak,dd=INITIAL,D(0)
        for e in equity:
            peak=max(peak,e)
            dd=max(dd,1-e/peak)
        avg,sd=st.mean(daily),st.stdev(daily)
        years={}
        for j,x in enumerate(daily,start):
            y=str(dt.datetime.fromtimestamp(bars[j][0],dt.UTC).year)
            years[y]=years.get(y,1.0)*(1+x)
        out={"net_return":float(equity[-1]/INITIAL-1),"annualized_mean":avg*365,"annualized_volatility":sd*math.sqrt(365),"sharpe":avg/sd*math.sqrt(365) if sd else None,"max_drawdown":float(dd),"mean_close_exposure":st.mean(exposures),"turnover_sum":float(turnover),"trade_count":trades,"cost_usd":float(fees),"terminal_equity":str(equity[-1]),"liquidation_sensitivity_return":float((equity[-1]-units*bars[-1][4]*c)/INITIAL-1),"calendar_year_return":{y:v-1 for y,v in years.items()}}
    return out,daily
def bootstrap(excess):
    n=len(excess)
    prefix=[0.0]
    for x in excess:
        prefix.append(prefix[-1]+x)
    full,rem=divmod(n,14)
    sums=[prefix[i+14]-prefix[i] for i in range(n-13)]
    tail=[prefix[i+rem]-prefix[i] for i in range(n-13)]
    rng=random.Random(20261206)
    draws=[]
    for _ in range(20000):
        val=sum(sums[rng.randrange(len(sums))] for _ in range(full))
        if rem:
            val+=tail[rng.randrange(len(tail))]
        draws.append(val*365/n)
    draws.sort()
    def quantile(p):
        pos=(len(draws)-1)*p
        i=int(pos)
        return draws[i]+(draws[min(i+1,len(draws)-1)]-draws[i])*(pos-i)
    return {"annualized_mean_excess":st.mean(excess)*365,"lower_95":quantile(.025),"upper_95":quantile(.975),"days":n,"block_days":14,"replicates":20000,"interpretation":"IN_SAMPLE_DESCRIPTIVE_ONLY"}
def evaluate(bars):
    threshold,exposure,targets=fit(bars)
    start=min(targets)
    result={"threshold":threshold,"development_target_exposure":str(exposure),"decision_count":len(targets),"first_execution_ts":bars[start][0],"scenarios":{}}
    for name,c in (("base",D(".0047")),("adverse",D(".0094"))):
        output,series={},{}
        for label,ts in (("regime",targets),("exposure_matched",dict.fromkeys(targets,exposure)),("buy_hold",{start:D(1)}),("cash",{})):
            output[label],series[label]=simulate(bars,start,ts,c)
        output["paired_excess"]=bootstrap([a-b for a,b in zip(series["regime"],series["exposure_matched"],strict=True)])
        result["scenarios"][name]=output
    return result
def self_test():
    lo=START; hi=lo+dt.timedelta(days=1)
    row=[epoch(lo),1,3,2,2,1]
    assert decode(json.dumps([row]).encode(),lo,hi)[0][0][1]==2
    for bad in ([],[row,row],[[epoch(hi),1,3,2,2,1]],[[epoch(lo),3,1,2,2,1]]):
        try:
            decode(json.dumps(bad).encode(),lo,hi)
        except ValueError:
            pass
        else:
            raise AssertionError("bad data accepted")
    with localcontext() as ctx:
        ctx.prec=40
        c,u,fee,n=rebalance(D(10000),D(0),D(60000),D(1),D(".0047"))
        assert c==0 and u>0 and fee>0
        c,u,fee2,n=rebalance(c,u,D(60000),D(0),D(".0047"))
        assert u==0 and abs(c-(D(10000)-fee-fee2))<D("1e-30")
    print("OFFLINE_SMOKE_PASS",flush=True)
def main():
    self_test()
    if sys.argv[1:]==["--self-test"]:
        return
    if len(sys.argv)!=2:
        raise ValueError("expected output path")
    path=Path(sys.argv[1])
    with tempfile.TemporaryDirectory(prefix="r1-private-") as work:
        data,receipts=acquire(Path(work))
        normalized={p:sha(json.dumps([[str(x) for x in b] for b in data[p]],separators=(",",":")).encode()) for p in PRODUCTS}
        report={"study":"R1-VOL-REGIME-v1","scope":"HISTORICAL_DEVELOPMENT_ONLY","implementation":"compact independent remote runner; not exact local candidate","code_sha256":sha(Path(__file__).read_bytes()),"start":str(START),"end_exclusive":str(END),"rows_per_product":{p:len(data[p]) for p in PRODUCTS},"source_receipts":receipts,"normalized_sha256":normalized,"raw_retention":"temporary runner only; no raw public upload","availability":"assumed historical bar end, not measured","products":{p:evaluate(data[p]) for p in PRODUCTS},"promotion":"NOT_ELIGIBLE_IN_SAMPLE","alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA","execution_authorized":False}
        with path.open("x") as f:
            json.dump(report,f,indent=2,allow_nan=False)
        print("R1_REPORT_SHA256="+sha(path.read_bytes()),flush=True)
        print("R1_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":
    main()
