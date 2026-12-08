"""R10 monthly equal-unit spot/perpetual carry; historical research only."""
import calendar,csv,datetime as dt,hashlib,io,json,math,random,statistics as st,sys,threading,time,zipfile
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError
from concurrent.futures import ThreadPoolExecutor
ROOT="https://data.binance.vision/data/"
SYMS=("BTCUSDT","ETHUSDT");KINDS=("spot","perp","mark","funding")
MONTHS=[f"{y}-{m:02d}" for y in range(2021,2025) for m in range(1,13)]
H=3600;LOCK=threading.Lock();NEXT=0.
def sha(b):return hashlib.sha256(b).hexdigest()
def epoch(d):return int(dt.datetime.fromisoformat(d).replace(tzinfo=dt.UTC).timestamp())
def bounds(m):
    y,mo=map(int,m.split("-"));lo=epoch(m+"-01");return lo,lo+calendar.monthrange(y,mo)[1]*24*H
def get(url,cap):
    global NEXT
    for i in range(3):
        with LOCK:
            time.sleep(max(0,NEXT-time.monotonic()));NEXT=time.monotonic()+.12
        try:
            with urlopen(Request(url,headers={"User-Agent":"R10-historical-research/1.0"}),timeout=25) as r:
                if r.status!=200 or r.geturl()!=url:raise ValueError("HTTP_REDIRECT")
                b=r.read(cap+1)
            if len(b)>cap:raise ValueError("SIZE")
            return b
        except HTTPError as e:
            if i==2 or e.code not in (429,500,502,503,504):raise
        except (URLError,TimeoutError):
            if i==2:raise
        time.sleep(2**i)
def num(x):
    v=float(x)
    if not math.isfinite(v):raise ValueError("FINITE")
    return v
def decode(raw,kind,month):
    lo,hi=bounds(month)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        m=z.infolist()
        if len(m)!=1 or m[0].is_dir() or m[0].file_size>4_000_000:raise ValueError("ZIP_SCHEMA")
        rows=list(csv.reader(io.StringIO(z.read(m[0]).decode("utf-8-sig"))))
    if not rows:raise ValueError("EMPTY")
    if kind=="funding":
        if rows[0]!=["calc_time","funding_interval_hours","last_funding_rate"]:raise ValueError("FUNDING_HEADER")
        out={}
        for row in rows[1:]:
            if len(row)!=3 or num(row[1])!=8:raise ValueError("FUNDING_INTERVAL")
            rawt=int(row[0])/1000;t=round(rawt/H)*H
            v=num(row[2])
            if abs(rawt-t)>60 or t% (8*H) or t in out or abs(v)>.1:raise ValueError("FUNDING_TIME_RATE")
            out[t]=(v,rawt)
        if sorted(out)!=list(range(lo,hi,8*H)):raise ValueError("FUNDING_GRID")
        return out
    if not rows[0][0].isdigit():
        if rows[0][0].lower().replace("_","")!="opentime":raise ValueError("KLINE_HEADER")
        rows=rows[1:]
    out={}
    for row in rows:
        if len(row)!=12:raise ValueError("KLINE_WIDTH")
        ms=int(row[0]);t=ms//1000
        if ms!=t*1000 or t%H or int(row[6])!=ms+H*1000-1 or t in out:raise ValueError("KLINE_TIME")
        o,h,l,c=map(num,row[1:5])
        if not 0<l<=min(o,c)<=max(o,c)<=h:raise ValueError("OHLC")
        out[t]=(o,h,l,c)
    if sorted(out)!=list(range(lo,hi,H)):raise ValueError("HOURLY_GRID")
    return out
def fetch(key):
    s,k,m=key
    if s not in SYMS or k not in KINDS or m not in MONTHS:raise ValueError("SCOPE")
    if k=="funding":
        name=f"{s}-fundingRate-{m}.zip";path=f"futures/um/monthly/fundingRate/{s}/{name}"
    else:
        typ="markPriceKlines" if k=="mark" else "klines"
        prefix="spot" if k=="spot" else "futures/um"
        name=f"{s}-1h-{m}.zip";path=f"{prefix}/monthly/{typ}/{s}/1h/{name}"
    url=ROOT+path;rec={"symbol":s,"kind":k,"month":m,"url":url}
    try:
        raw=get(url,2_000_000);expected=get(url+".CHECKSUM",2000).decode("ascii").split()
        digest=sha(raw)
        if len(expected)!=2 or expected[0].lower()!=digest or expected[1].lstrip("*")!=name:raise ValueError("CHECKSUM")
        rec.update(sha256=digest,bytes=len(raw),checksum_verified=True)
        data=decode(raw,k,m);rec.update(status="PASS",rows=len(data))
        return key,data,rec
    except (ValueError,HTTPError,URLError,TimeoutError,zipfile.BadZipFile,UnicodeError,IndexError) as e:
        rec.update(status="REJECT",reason=str(e)[:180]);return key,None,rec
def month_result(m,a,c):
    lo,hi=bounds(m);entry=lo+H;exit=hi-H
    S,F,M,R=(a[k] for k in KINDS)
    s0,s1=S[entry][0],S[exit][0];f0,f1=F[entry][0],F[exit][0]
    q=.4/(s0+.4*c*(s0+f0));entry_fee=c*q*(s0+f0);margin=1-q*s0-entry_fee
    assert math.isclose(q*s0,.4*(1-entry_fee),rel_tol=1e-12)
    funded=0.;min_buffer=1e9;min_ratio=1e9;breach=None;payments=0
    for t in range(entry,exit,H):
        mark=M[t];payment=q*mark[0]*R[t][0] if t in R else 0.
        # Apply adverse funding before high and favorable funding after high.
        adverse=margin+funded+min(payment,0.)+q*(f0-mark[1])
        threshold=.05*q*mark[1];buffer=adverse-threshold
        min_buffer=min(min_buffer,buffer);min_ratio=min(min_ratio,adverse/(q*mark[1]))
        if buffer<=0 and breach is None:breach=t
        if t in R:payments+=1
        funded+=payment
    # Include exit-time mark open, not post-exit hourly high.
    v=margin+funded+q*(f0-M[exit][0]);threshold=.05*q*M[exit][0]
    min_buffer=min(min_buffer,v-threshold);min_ratio=min(min_ratio,v/(q*M[exit][0]))
    if v<=threshold and breach is None:breach=exit
    spot=q*(s1-s0);short=q*(f0-f1);basis=spot+short
    exit_fee=c*q*(s1+f1);net=funded+basis-entry_fee-exit_fee
    wealth=q*s1+margin+funded+short-exit_fee
    if not math.isclose(wealth-1,net,abs_tol=1e-12):raise ValueError("CASHFLOW")
    return {"date":m+"-01","entry":entry,"exit":exit,"qty":q,"spot_entry":s0,"spot_exit":s1,"perp_entry":f0,"perp_exit":f1,"entry_margin":margin,"funding_income":funded,"spot_pnl":spot,"short_pnl":short,"basis_pnl":basis,"fees":entry_fee+exit_fee,"net":net if breach is None else None,"pre_liquidation_hypothetical_net":net,"funding_payments":payments,"margin_buffer_min":min_buffer,"min_margin_equity_to_notional":min_ratio,"margin_proxy_breach":breach}
def ci(v):
    if len(v)<3:raise ValueError("CI")
    rng=random.Random(20261208);n=len(v);out=[]
    for _ in range(10000):
        x=[]
        while len(x)<n:
            j=rng.randrange(n-2);x.extend(v[j:j+3])
        out.append(st.mean(x[:n]))
    out.sort();return [out[250],out[9750]]
def summarize(rows,conditional=False):
    active=[r for r in rows if not conditional or r["conditional_active"]]
    bad=[r for r in active if r["margin_proxy_breach"] is not None]
    result={"months":len(rows),"active_months":len(active),"margin_proxy_breaches":len(bad),"breach_dates":[r["date"] for r in bad],"mean_funding_all_months":sum(r["funding_income"] for r in active)/len(rows),"mean_basis_all_months":sum(r["basis_pnl"] for r in active)/len(rows),"mean_fees_all_months":sum(r["fees"] for r in active)/len(rows),"min_margin_buffer":min((r["margin_buffer_min"] for r in active),default=None),"min_margin_ratio":min((r["min_margin_equity_to_notional"] for r in active),default=None)}
    if bad:result.update(status="BLOCKED_MARGIN_PROXY",mean_net=None,cumulative=None);return result
    v=[r["net"] if not conditional or r["conditional_active"] else 0. for r in rows]
    result.update(status="EVALUATED",mean_net=st.mean(v),cumulative=math.prod(1+x for x in v)-1,positive_months=sum(x>0 for x in v),worst_month=min(v),ci95=ci(v),year_net={y:math.prod(1+x for r,x in zip(rows,v,strict=True) if r["date"][:4]==y)-1 for y in sorted({r["date"][:4] for r in rows})})
    return result
def smoke():
    m="2021-01";lo,hi=bounds(m)
    a={k:{t:(100.,100.,100.,100.) for t in range(lo,hi,H)} for k in ("spot","perp","mark")}
    a["funding"]={t:(.0001,t) for t in range(lo,hi,8*H)}
    v=month_result(m,a,.0025)
    assert v["margin_proxy_breach"] is None and abs(v["basis_pnl"])<1e-15
    assert math.isclose(v["funding_income"],v["qty"]*100*.0001*v["funding_payments"])
    assert math.isclose(v["net"],v["funding_income"]-v["fees"])
    a["mark"][lo+2*H]=(100.,1000.,100.,100.)
    assert month_result(m,a,0)["net"] is None
    print("R10_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=2:raise ValueError("ARGS")
    keys=[(s,k,m) for s in SYMS for m in MONTHS for k in KINDS]
    data={};receipts=[]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i,(key,v,rec) in enumerate(pool.map(fetch,keys),1):
            data[key]=v;receipts.append(rec)
            if i%48==0:print("R10_FILES",i,len(keys),flush=True)
    report={"scope":"RETROSPECTIVE_NOT_BLIND","code_sha256":sha(Path(__file__).read_bytes()),"protocol_sha256":sha(Path(__file__).with_name("r10_protocol.json").read_bytes()),"files":len(keys),"verified_files":sum(r["status"]=="PASS" for r in receipts),"rows":sum(r.get("rows",0) for r in receipts),"rejected":[r for r in receipts if r["status"]!="PASS"],"coverage_pass":all(v is not None for v in data.values()),"products":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA","limitations":["hourly mark open approximates funding notional; settlement jitter within 60s","hourly mark high and fixed 5% margin buffer are stress proxy, not exchange liquidation model","equal base quantity neutralizes price changes only under ideal fills, basis remains","separate monthly round trips conservative; no continuous roll or transfers","USDT denomination not USD; no interest, tax, credit, operational or legal risk cost","no actual order book fill, historical fee schedule or availability attestation","2023-24 reused retrospective; no blind claim; raw ZIPs not retained"]}
    details={}
    if report["coverage_pass"]:
        for s in SYMS:
            allrates={t:r for m in MONTHS for t,r in data[s,"funding",m].items()}
            results={};details[s]={}
            for bps in (0,10,25,47):
                monthly=[]
                for m in MONTHS:
                    a={k:data[s,k,m] for k in KINDS};z=month_result(m,a,bps/10000)
                    t=z["entry"];past=[r[0] for k,r in allrates.items() if t-7*24*H<=k<t-H]
                    pred=sum(past)*(bounds(m)[1]-bounds(m)[0])/(7*24*H) if len(past)>=20 else None
                    z.update(prior_funding_projection=pred,conditional_active=pred is not None and pred>4*.0025)
                    monthly.append(z)
                details[s][str(bps)]=monthly
                results[str(bps)]={part:{n:summarize(g,n=="conditional") for n in ("always","conditional")} for part,g in (("development",monthly[:24]),("validation",monthly[24:]))}
            report["products"][s]=results
            print("R10_PRODUCT",s,flush=True)
    out=Path(sys.argv[1]);out.write_text(json.dumps({**report,"receipts":receipts,"monthly_rows":details},indent=2,allow_nan=False))
    print("R10_REPORT_SHA256="+sha(out.read_bytes()),flush=True)
    print("R10_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
