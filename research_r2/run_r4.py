"""R4: retrospective, bounded public archive join; no execution."""
import csv, datetime as dt, hashlib, io, json, math, statistics as st, sys
import threading, time, urllib.error, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen
import run_r3 as r3
ROOT="https://data.binance.vision/data/futures/um/"
R3_SHA="7cd397c46425b1cdeb6705a4de995760f66afc4a5b2cf93b384d023d83e4b27e"
SYMBOLS={"BTC-USD":"BTCUSDT","ETH-USD":"ETHUSDT"}
LOCK=threading.Lock(); NEXT=0.0
RECEIPTS=[]
def sha(raw):return hashlib.sha256(raw).hexdigest()
def get(url,cap):
    global NEXT
    for i in range(3):
        with LOCK:
            time.sleep(max(0,NEXT-time.monotonic()))
            NEXT=time.monotonic()+.09
        try:
            with urlopen(Request(url,headers={"User-Agent":"R4-research/1.0"}),timeout=25) as res:
                if res.status!=200 or res.geturl()!=url:raise ValueError("HTTP_OR_REDIRECT")
                raw=res.read(cap+1)
            if len(raw)>cap:raise ValueError("BYTE_LIMIT")
            return raw
        except urllib.error.HTTPError as e:
            if e.code==404: return None
            if e.code not in (429,500,502,503,504) or i==2:raise
        except urllib.error.URLError:
            if i==2:raise
        time.sleep(2**i)
def finite(x):
    v=float(x)
    if not math.isfinite(v):raise ValueError("NONFINITE")
    return v
def parse(raw,kind,symbol,suffix):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        m=z.infolist()
        if len(m)!=1 or m[0].is_dir() or m[0].file_size>3_000_000:raise ValueError("ZIP_SCHEMA")
        reader=csv.DictReader(io.StringIO(z.read(m[0]).decode("utf-8-sig")))
        rows=list(reader)
    if not 1<=len(rows)<=1000 or any(None in row for row in rows):raise ValueError("CSV_SCHEMA")
    out={}
    for row in rows:
        if kind=="fundingRate":
            t=int(row["calc_time"])/1000
            when=dt.datetime.fromtimestamp(t,dt.UTC)
            v=finite(row["last_funding_rate"])
            if when.strftime("%Y-%m")!=suffix or not 0<finite(row["funding_interval_hours"])<=24:raise ValueError("FUNDING_SCOPE")
        else:
            when=dt.datetime.fromisoformat(row["create_time"])
            if when.tzinfo is None:when=when.replace(tzinfo=dt.UTC)
            if when.utcoffset()!=dt.timedelta(0):raise ValueError("TZ")
            t=when.timestamp();v=finite(row["sum_open_interest"])
            if when.date().isoformat()!=suffix or row["symbol"]!=symbol or v<=0 or t%300:raise ValueError("OI_SCOPE")
        if t in out:raise ValueError("DUPLICATE_TIME")
        out[t]=v
    if list(out)!=sorted(out):raise ValueError("UNSORTED")
    return out
def fetch(key):
    symbol,kind,suffix=key
    if symbol not in SYMBOLS.values() or not "2021-01"<=suffix[:7]<"2025-01":raise ValueError("SCOPE")
    period="monthly" if kind=="fundingRate" else "daily"
    filename=f"{symbol}-{kind}-{suffix}.zip"
    url=ROOT+f"{period}/{kind}/{symbol}/{filename}"
    raw=get(url,2_000_000)
    rec={"symbol":symbol,"kind":kind,"period":suffix,"url":url}
    if raw is None:
        rec["status"]="MISSING_404";return key,None,rec
    expected=get(url+".CHECKSUM",2000)
    actual=sha(raw)
    if expected is None:raise ValueError("CHECKSUM_MISSING")
    parts=expected.decode("ascii").split()
    if len(parts)!=2 or parts[0].lower()!=actual or parts[1].lstrip("*")!=filename:raise ValueError("CHECKSUM_MISMATCH")
    # Fail closed on integrity/schema failures rather than cherry-pick rows.
    try:
        data=parse(raw,kind,symbol,suffix)
    except (ValueError,KeyError,UnicodeError,zipfile.BadZipFile) as exc:
        rec.update(status="REJECTED_SCHEMA",reason=str(exc)[:150],sha256=actual);return key,None,rec
    rec.update(status="VERIFIED",sha256=actual,rows=len(data),first=min(data),last=max(data))
    return key,data,rec
def join(row,symbol,archives):
    t=dt.datetime.fromisoformat(row["time_utc"]).timestamp()
    d=row["date"]
    f=archives.get((symbol,"fundingRate",d[:7]));o=archives.get((symbol,"metrics",d))
    if f is None or o is None:return None,"MISSING_ARCHIVE"
    times=[k for k in f if t-24*3600<=k<=t-3600]
    if not times:return None,"FUNDING_STALE"
    ft=max(times)
    tt=[t-75*60,t-15*60,t+5*60]
    if any(k not in o for k in tt):return None,"OI_TIMESTAMP_MISSING"
    funding=f[ft]
    pre=math.log(o[tt[1]]/o[tt[0]])
    post=math.log(o[tt[2]]/o[tt[1]])
    shock=row["shock"]
    vals=[funding,pre,funding*shock,post,post*shock]
    if not all(math.isfinite(x) for x in vals):raise ValueError("FEATURE")
    return {**row,"x":row["x"][:6]+vals,"funding":funding,"funding_timestamp":ft,"oi_pre_log_change":pre,"oi_post_log_change":post,"oi_timestamps":tt},"OK"
def coverage(rows):
    return {p:{k:sum(r["kind"]==k for r in rows if (r["date"]<"2023")== (p=="train")) for k in ("CPI","NFP","FOMC")} for p in ("train","validation")}
def adequate(c):
    return all(v["CPI"]>=18 and v["NFP"]>=18 and v["FOMC"]>=12 and sum(v.values())>=52 for v in c.values())
def study(train,test):
    names=[("intercept",0),("price",6),("crowding",9),("unwinding",11)]
    result={"train_n":len(train),"validation_n":len(test),"targets":{}}
    for target in ("return","abs_return"):
        models={name:r3.fit(train,k,target) for name,k in names}
        preds={name:[max(0,r3.predict(m,r["x"])) if target=="abs_return" else r3.predict(m,r["x"]) for r in test] for name,m in models.items()}
        losses={name:[(p-r[target])**2 for p,r in zip(pp,test,strict=True)] for name,pp in preds.items()}
        a={"models":models,"mse":{k:st.mean(v) for k,v in losses.items()},"increments":{}}
        for left,right in (("price","crowding"),("crowding","unwinding")):
            diff=[x-y for x,y in zip(losses[left],losses[right],strict=True)]
            a["increments"][right]={"vs":left,"relative_mse_improvement":st.mean(diff)/st.mean(losses[left]),"ci_bonferroni":r3.ci(test,diff,.05/4)}
        if target=="return":
            a["economics"]={}
            for label,c in r3.COSTS.items():
                flags={k:[p>(1+c)/(1-c)-1 for p in ps] for k,ps in preds.items()}
                flags["cash"]=[False]*len(test)
                flags["always"]=[True]*len(test)
                econ={};nets={}
                for name,mask in flags.items():
                    econ[name],nets[name]=r3.trade(test,mask,c)
                for name in ("crowding","unwinding"):
                    dif=[x-y for x,y in zip(nets[name],nets["price"],strict=True)]
                    econ[name]["increment_vs_price"]=st.mean(dif)
                    econ[name]["increment_ci95"]=r3.ci(test,dif)
                a["economics"][label]=econ
        result["targets"][target]=a
    # Descriptive conditioned observations; no threshold learned from validation.
    result["descriptive"]={}
    for label,rows in (("development",train),("validation",test)):
        out={}
        for conflict in (False,True):
            for shrink in (False,True):
                g=[r for r in rows if (r["funding"]*r["shock"]<0)==conflict and (r["oi_post_log_change"]<0)==shrink]
                out[f"opposite_funding_shock={conflict},oi_decline={shrink}"]={"n":len(g),"mean_abs_return":st.mean(r["abs_return"] for r in g) if g else None,"mean_signed_followthrough":st.mean(math.copysign(1,r["shock"])*r["return"] for r in g) if g else None}
        result["descriptive"][label]=out
    return result
def smoke():
    t=dt.datetime(2022,6,15,18,tzinfo=dt.UTC).timestamp()
    row={"time_utc":"2022-06-15T18:00:00Z","date":"2022-06-15","shock":-.02,"x":[0.]*9}
    a={("BTCUSDT","fundingRate","2022-06"):{t-7200:.001,t+1:-9.},("BTCUSDT","metrics","2022-06-15"):{t-4500:100,t-900:110,t+300:99,t+1800:999}}
    z,why=join(row,"BTCUSDT",a)
    assert why=="OK" and len(z["x"])==11 and z["funding"]==.001 and z["oi_post_log_change"]<0
    a[("BTCUSDT","metrics","2022-06-15")][t+1800]=5
    assert join(row,"BTCUSDT",a)[0]["x"]==z["x"]
    del a[("BTCUSDT","metrics","2022-06-15")][t+300]
    assert join(row,"BTCUSDT",a)[0] is None
    print("R4_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=3:raise ValueError("INPUT_OUTPUT")
    raw=Path(sys.argv[1]).read_bytes()
    if sha(raw)!=R3_SHA:raise ValueError("R3_DIGEST")
    prior=json.loads(raw); rows={p:prior["products"][p]["rows"] for p in SYMBOLS}
    if prior["execution_authorized"] is not False or any(len(v)!=128 for v in rows.values()):raise ValueError("R3_SCOPE")
    ids=lambda rs:[(x["date"],x["kind"],x["time_utc"]) for x in rs]
    if ids(rows["BTC-USD"])!=ids(rows["ETH-USD"]):raise ValueError("UNPAIRED_R3")
    keys=sorted({(SYMBOLS[p],k,r["date"][:7] if k=="fundingRate" else r["date"]) for p in SYMBOLS for r in rows[p] for k in ("fundingRate","metrics")})
    archives={}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i,(key,data,rec) in enumerate(pool.map(fetch,keys),1):
            archives[key]=data;RECEIPTS.append(rec)
            if i%40==0:print("R4_FILES",i,"/",len(keys),flush=True)
    joined={};missing={}
    for p,rs in rows.items():
        joined[p]={};missing[p]=[]
        for row in rs:
            z,reason=join(row,SYMBOLS[p],archives)
            key=(row["date"],row["kind"])
            if z is not None:joined[p][key]=z
            else:missing[p].append({"date":key[0],"kind":key[1],"reason":reason})
    common=sorted(set.intersection(*(set(x) for x in joined.values())))
    paired={p:[joined[p][k] for k in common] for p in SYMBOLS}
    cov=coverage(paired["BTC-USD"])
    result={"scope":"RETROSPECTIVE_NOT_BLIND","r3_report_sha256":R3_SHA,"code_sha256":sha(Path(__file__).read_bytes()),"protocol_sha256":sha(Path(__file__).with_name("r4_protocol.json").read_bytes()),"source_files_requested":len(keys),"source_files_verified":sum(x["status"]=="VERIFIED" for x in RECEIPTS),"source_rows_verified":sum(x.get("rows",0) for x in RECEIPTS),"paired_events":len(common),"coverage":cov,"missing":missing,"coverage_pass":adequate(cov),"products":{},"limitations":["historical publication times unverified; assumed conservative lag","Binance USDT perpetual positioning is cross-venue proxy for Coinbase USD spot","OI decrease not proof of forced liquidation; no direct liquidation feed","same 2023-24 retrospective validation reused after earlier studies; no blind claims","raw vendor ZIP not retained; checksum verified and URLs/hashes retained","47/94 bps assumed spot trading costs, not measured"],"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA"}
    if result["coverage_pass"]:
        for p,rs in paired.items():
            train=[r for r in rs if r["date"]<"2023"];test=[r for r in rs if r["date"]>="2023"]
            result["products"][p]=study(train,test)
            print("R4_PRODUCT_COMPLETE",p,flush=True)
    full={**result,"source_receipts":RECEIPTS,"joined_rows":paired}
    out=Path(sys.argv[2]);out.write_text(json.dumps(full,indent=2,allow_nan=False))
    print("R4_REPORT_SHA256="+sha(out.read_bytes()),flush=True)
    print("R4_AGGREGATE="+json.dumps(result,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
