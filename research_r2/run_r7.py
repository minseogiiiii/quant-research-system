"""R7 source admission and conditional exploratory evaluation; no raw redistribution."""
import datetime as dt, hashlib, html, json, math, re, statistics as st, sys, time, threading
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError
from concurrent.futures import ThreadPoolExecutor
import run_r3 as r3
PIN="c3e2d4c79868ee516dc0ed111e1e4a28608a3a8b"
BLOB="7d517f569a1f8eca64ab052499c4a22e61bbb64f"
URL=f"https://raw.githubusercontent.com/superpilot69/fred-us-macro-open-data/{PIN}/data/investing-us-macro-consensus.json"
R3_SHA="7cd397c46425b1cdeb6705a4de995760f66afc4a5b2cf93b384d023d83e4b27e"
IDS={"CPI":733,"NFP":227}
LOCK=threading.Lock(); NEXT=0.
def sha(b):return hashlib.sha256(b).hexdigest()
def get(url,cap):
    with urlopen(Request(url,headers={"User-Agent":"R7-academic-research/1.0","Accept":"*/*"}),timeout=20) as res:
        if res.status!=200 or res.geturl()!=url:raise ValueError("HTTP_OR_REDIRECT")
        b=res.read(cap+1)
    if len(b)>cap:raise ValueError("BYTE_LIMIT")
    return b
def number(v):
    if type(v) not in (int,float) or not math.isfinite(v):raise ValueError("NUMERIC")
    return float(v)
def snapshot(raw,events):
    if hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()!=BLOB:raise ValueError("GIT_BLOB_MISMATCH")
    data=json.loads(raw); out={}; issues={}; units={}
    for kind,eid in IDS.items():
        series=[s for s in data["series"] if s["eventId"]==eid]
        if len(series)!=1:raise ValueError("SERIES")
        rows=series[0]["occurrences"]
        units[kind]=sorted({str(x.get("unit")) for x in rows if x.get("occurrenceTime","")[:10] in {d for d,k in events if k==kind}})
        for (d,k),t in events.items():
            if k!=kind:continue
            g=[x for x in rows if x.get("occurrenceTime","")[:10]==d]
            if len(g)!=1:issues[d,k]="MISSING_OR_DUPLICATE_DATE";continue
            x=g[0]
            if dt.datetime.fromisoformat(x["occurrenceTime"]).timestamp()!=t:issues[d,k]="TIME_MISMATCH";continue
            try:a,f=number(x["actual"]),number(x["forecast"])
            except (KeyError,ValueError):issues[d,k]="MISSING_OR_INVALID_VALUE";continue
            # Explicit unit normalization: source number for payroll may be persons or thousands.
            # Validate scale against official first print before accepting; do not alter sign.
            out[d,k]=(a,f,str(x.get("unit")),x.get("referencePeriod"))
    return out,issues,units
def release_text(raw):
    s=html.unescape(re.sub(r"<[^>]*>"," ",raw.decode("utf-8","replace")))
    return re.sub(r"\s+"," ",s)
def first_print(kind,s):
    # Restrict to first headline section, then exact patterns for the headline series.
    if kind=="CPI":
        pat=r"Over the last 12 months, the all items index (increased|rose|decreased|declined|fell) ([0-9]+\.[0-9]+) percent before seasonal adjustment"
        m=re.search(pat,s,re.I)
        if m:return (-1 if m[1].lower() in ("decreased","declined","fell") else 1)*float(m[2])
        raise ValueError("CPI_HEADLINE_PATTERN")
    pat=r"Total nonfarm payroll employment (increased|rose|grew|decreased|declined|fell|changed little(?: by)?) (?:by )?\(?([+-]?[0-9][0-9,]*)\)? (?:in|over) "
    m=re.search(pat,s,re.I)
    if m:
        v=int(m[2].replace(",",""))
        return (-abs(v) if m[1].lower() in ("decreased","declined","fell") else v)
    raise ValueError("NFP_HEADLINE_PATTERN")
def audit(item):
    global NEXT
    (d,k),(a,f,u,ref)=item
    name="cpi" if k=="CPI" else "empsit"
    date=dt.date.fromisoformat(d)
    url="https://www.bls.gov/news.release/archives/"+name+"_"+date.strftime("%m%d%Y")+".htm"
    with LOCK:
        time.sleep(max(0,NEXT-time.monotonic()));NEXT=time.monotonic()+.5
    try:
        raw=get(url,4_000_000)
        actual=first_print(k,release_text(raw))
    except HTTPError as e:return (d,k),None,{"status":"HTTP_"+str(e.code),"url":url}
    except (ValueError,URLError,TimeoutError) as e:return (d,k),None,{"status":type(e).__name__,"detail":str(e)[:100],"url":url}
    # For NFP, derive scale solely from source unit and official value; reject ambiguity except zero (scale irrelevant to actual but not forecast).
    if k=="CPI":
        if u!="%" or abs(a-actual)>1e-8:return (d,k),None,{"status":"ACTUAL_MISMATCH_OR_UNIT","url":url,"sha256":sha(raw)}
        scale=1.
    else:
        # Investing snapshot uses absolute numbers or thousand units depending on export.
        possibilities=[s for s in (1.,1000.) if abs(a*s-actual)<.0001]
        if len(possibilities)!=1:return (d,k),None,{"status":"ACTUAL_MISMATCH_OR_AMBIGUOUS_SCALE","url":url,"sha256":sha(raw)}
        scale=possibilities[0]
    return (d,k),(actual,f*scale),{"status":"VERIFIED_ACTUAL","url":url,"sha256":sha(raw),"scale":scale}
def coverage(keys):
    return {s:{k:sum(kk==k and (d<"2023")== (s=="train") for d,kk in keys) for k in IDS} for s in ("train","validation")}
def study(rows,verified):
    a=[r for r in rows if (r["date"],r["kind"]) in verified]
    train=[r for r in a if r["date"]<"2023"]
    scales={}
    for k in IDS:
        sur=[verified[r["date"],k][0]-verified[r["date"],k][1] for r in train if r["kind"]==k]
        scales[k]=st.stdev(sur)
        if scales[k]<=0:raise ValueError("ZERO_SCALE")
    for i,r in enumerate(a):
        v,f=verified[r["date"],r["kind"]];z=(v-f)/scales[r["kind"]]
        # Surprise: actual minus forecast; positive CPI/NFP are not assumed to have the same economic direction.
        a[i]={**r,"x":r["x"][:6]+[z if r["kind"]=="CPI" else 0.,z if r["kind"]=="NFP" else 0.,abs(z),z*r["shock"]],"surprise":z}
    train=[r for r in a if r["date"]<"2023"];test=[r for r in a if r["date"]>="2023"]
    out={"n_train":len(train),"n_validation":len(test),"targets":{},"initial_association":{}}
    for label,part in (("train",train),("validation",test)):
        out["initial_association"][label]={k:st.correlation([r["surprise"] for r in part if r["kind"]==k],[r["shock"] for r in part if r["kind"]==k]) for k in IDS}
    names=[("mean",0),("price",6),("surprise",10)]
    for target in ("return","abs_return"):
        m={n:r3.fit(train,k,target) for n,k in names}
        p={n:[max(0,r3.predict(v,r["x"])) if target=="abs_return" else r3.predict(v,r["x"]) for r in test] for n,v in m.items()}
        loss={n:[(v-r[target])**2 for v,r in zip(vs,test,strict=True)] for n,vs in p.items()}
        dif=[x-y for x,y in zip(loss["price"],loss["surprise"],strict=True)]
        z={"mse":{n:st.mean(v) for n,v in loss.items()},"increment":st.mean(dif)/st.mean(loss["price"]),"ci_adjusted":r3.ci(test,dif,.05/2)}
        if target=="return":
            z["economics"]={}
            for label,c in r3.COSTS.items():
                econ={}
                for n,vs in p.items():
                    mask=[v>(1+c)/(1-c)-1 for v in vs]
                    econ[n]=r3.trade(test,mask,c)[0]
                z["economics"][label]=econ
        out["targets"][target]=z
    return out
def smoke():
    assert first_print("CPI","Over the last 12 months, the all items index increased 8.3 percent before seasonal adjustment")==8.3
    assert first_print("NFP","Total nonfarm payroll employment increased by 315,000 in August")==315000
    assert first_print("NFP","Total nonfarm payroll employment fell by 10,000 in June")==-10000
    print("R7_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=3:raise ValueError("ARGS")
    raw=Path(sys.argv[1]).read_bytes()
    if sha(raw)!=R3_SHA:raise ValueError("R3_DIGEST")
    prior=json.loads(raw);rows={p:[r for r in prior["products"][p]["rows"] if r["kind"] in IDS] for p in r3.PRODUCTS}
    events={(r["date"],r["kind"]):dt.datetime.fromisoformat(r["time_utc"]).timestamp() for r in rows["BTC-USD"]}
    if len(events)!=96 or any(len(v)!=96 for v in rows.values()):raise ValueError("EVENT_SCOPE")
    src=get(URL,5_000_000);matches,issues,units=snapshot(src,events)
    print("R7_SNAPSHOT_MATCHES",len(matches),flush=True)
    verified={};receipts={}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i,(key,val,rec) in enumerate(pool.map(audit,sorted(matches.items())),1):
            receipts[key]=rec
            if val is not None:verified[key]=val
            if i%20==0:print("R7_BLS_ATTEMPTS",i,flush=True)
    cov=coverage(verified);gate=all(n>=20 for v in cov.values() for n in v.values())
    reasons={}
    for v in list(issues.values())+[r["status"] for r in receipts.values() if r["status"]!="VERIFIED_ACTUAL"]:reasons[v]=reasons.get(v,0)+1
    report={"scope":"RETROSPECTIVE_SOURCE_ADMISSION_ONLY_UNLESS_COVERAGE_PASS","source_url":URL,"source_sha256":sha(src),"source_git_blob":BLOB,"protocol_sha256":sha(Path(__file__).with_name("r7_protocol.json").read_bytes()),"source_candidate_coverage":coverage(matches),"source_units":units,"verified_actual_coverage":cov,"candidate_matches":len(matches),"verified_actuals":len(verified),"reasons":reasons,"coverage_pass":gate,"bls_receipts":[{"date":d,"kind":k,**r} for (d,k),r in sorted(receipts.items())],"products":{},"limitations":["third-party historical snapshot; consensus as-of before release not attested; no production admission even if exploratory coverage passes","BLS actual verified only for successful headline parses; unmatched excluded without imputation","full snapshot includes outside study dates; filtered to calendar only","no raw data or individual consensus records published","2023-24 repeatedly inspected; not blind; candle fills and costs assumed"],"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA"}
    if gate:
        for p,rs in rows.items():report["products"][p]=study(rs,verified)
    out=Path(sys.argv[2]);out.write_text(json.dumps(report,indent=2,allow_nan=False))
    print("R7_REPORT_SHA256="+sha(out.read_bytes()),flush=True)
    print("R7_AGGREGATE="+json.dumps({k:v for k,v in report.items() if k!="bls_receipts"},separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
