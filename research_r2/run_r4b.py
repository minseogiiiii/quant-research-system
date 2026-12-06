"""Separate funding-only and BTC OI studies; original paired gate stays blocked."""
import csv, datetime as dt, hashlib, io, json, math, statistics as st, sys, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import run_r4 as r4
r3=r4.r3
PREVIOUS_SHA="497898f968c41474f4a798fd19e75526a9c04c0dc6c416ae26e973943c015bc6"
PARSER_AUDIT={}
original_parse=r4.parse
def revised_parse(raw,kind,symbol,suffix):
    if kind=="fundingRate":return original_parse(raw,kind,symbol,suffix)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        m=z.infolist()
        if len(m)!=1 or m[0].is_dir() or m[0].file_size>3_000_000:raise ValueError("ZIP_SCHEMA")
        rows=list(csv.DictReader(io.StringIO(z.read(m[0]).decode("utf-8-sig"))))
    if not 1<=len(rows)<=1000 or any(None in row for row in rows):raise ValueError("CSV_SCHEMA")
    out={}; conflicts=set(); identical=0; order=[]
    for row in rows:
        when=dt.datetime.fromisoformat(row["create_time"])
        if when.tzinfo is None:when=when.replace(tzinfo=dt.UTC)
        if when.utcoffset()!=dt.timedelta(0):raise ValueError("TZ")
        t=when.timestamp(); v=r4.finite(row["sum_open_interest"])
        if when.date().isoformat()!=suffix or row["symbol"]!=symbol or v<=0 or t%300:raise ValueError("OI_SCOPE")
        order.append(t)
        if t in out:
            if out[t]==v:identical+=1
            else:conflicts.add(t)
        else:out[t]=v
    for t in conflicts:out.pop(t,None)
    if not out:raise ValueError("EMPTY_AFTER_CONFLICT_EXCLUSION")
    with r4.LOCK:PARSER_AUDIT[symbol,kind,suffix]={"raw_rows":len(rows),"identical_duplicate_oi_rows":identical,"conflicting_timestamps_excluded":sorted(conflicts),"source_unsorted":order!=sorted(order),"valid_unique_timestamps":len(out)}
    return dict(sorted(out.items()))
def funding(row,symbol,data):
    t=dt.datetime.fromisoformat(row["time_utc"]).timestamp()
    f=data.get((symbol,"fundingRate",row["date"][:7]))
    if f is None:return None
    times=[k for k in f if t-86400<=k<=t-3600]
    if not times:return None
    ft=max(times);v=f[ft]
    return {**row,"x":row["x"][:6]+[v,v*row["shock"]],"funding":v,"funding_timestamp":ft}
def oi(row,data):
    t=dt.datetime.fromisoformat(row["time_utc"]).timestamp()
    o=data.get(("BTCUSDT","metrics",row["date"]))
    if o is None:return None
    tt=[t-4500,t-900,t+300]
    if any(k not in o for k in tt):return None
    pre=math.log(o[tt[1]]/o[tt[0]]);post=math.log(o[tt[2]]/o[tt[1]])
    return {**row,"x":row["x"]+[pre,post,post*row["shock"]],"oi_pre_log_change":pre,"oi_post_log_change":post,"oi_timestamps":tt}
def evaluate(rows,names,increments):
    train=[r for r in rows if r["date"]<"2023"];test=[r for r in rows if r["date"]>="2023"]
    result={"train_n":len(train),"validation_n":len(test),"coverage":r4.coverage(rows),"targets":{}}
    if not r4.adequate(result["coverage"]):
        result["status"]="BLOCKED_COVERAGE";return result
    result["status"]="EVALUATED_RETROSPECTIVE"
    for target in ("return","abs_return"):
        models={n:r3.fit(train,k,target) for n,k in names}
        preds={n:[max(0,r3.predict(m,r["x"])) if target=="abs_return" else r3.predict(m,r["x"]) for r in test] for n,m in models.items()}
        losses={n:[(p-r[target])**2 for p,r in zip(pp,test,strict=True)] for n,pp in preds.items()}
        v={"models":models,"mse":{n:st.mean(x) for n,x in losses.items()},"increments":{}}
        for left,right in increments:
            diff=[x-y for x,y in zip(losses[left],losses[right],strict=True)]
            v["increments"][right]={"vs":left,"relative_mse_improvement":st.mean(diff)/st.mean(losses[left]),"ci_bonferroni":r3.ci(test,diff,.05/6)}
        if target=="return":
            v["economics"]={}
            for label,c in r3.COSTS.items():
                flags={n:[p>(1+c)/(1-c)-1 for p in pp] for n,pp in preds.items()}
                flags["cash"]=[False]*len(test);flags["always"]=[True]*len(test)
                econ={};nets={}
                for n,mask in flags.items():econ[n],nets[n]=r3.trade(test,mask,c)
                for left,right in increments:
                    delta=[b-a for a,b in zip(nets[left],nets[right],strict=True)]
                    econ[right]["increment_vs_prior"]=st.mean(delta);econ[right]["increment_ci95"]=r3.ci(test,delta)
                v["economics"][label]=econ
        result["targets"][target]=v
    return result
def smoke():
    r4.smoke()
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        z.writestr("metrics.csv","create_time,symbol,sum_open_interest\n2022-06-15 00:10:00,BTCUSDT,10\n2022-06-15 00:00:00,BTCUSDT,20\n2022-06-15 00:05:00,BTCUSDT,30\n2022-06-15 00:05:00,BTCUSDT,31\n2022-06-15 00:10:00,BTCUSDT,10\n")
    v=revised_parse(buf.getvalue(),"metrics","BTCUSDT","2022-06-15")
    assert list(v.values())==[20.,10.] and PARSER_AUDIT["BTCUSDT","metrics","2022-06-15"]["identical_duplicate_oi_rows"]==1
    PARSER_AUDIT.clear()
    print("R4B_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=4:raise ValueError("ARGS")
    src=Path(sys.argv[1]).read_bytes();old=Path(sys.argv[2]).read_bytes()
    if r4.sha(src)!=r4.R3_SHA or r4.sha(old)!=PREVIOUS_SHA:raise ValueError("SOURCE_DIGEST")
    prior=json.loads(src);p4=json.loads(old)
    if p4["coverage_pass"] or p4["products"]:raise ValueError("ORIGINAL_GATE")
    rows={p:prior["products"][p]["rows"] for p in r4.SYMBOLS}
    old_receipts={(r["symbol"],r["kind"],r["period"]):r for r in p4["source_receipts"]}
    keys=sorted({(r4.SYMBOLS[p],"fundingRate",r["date"][:7]) for p in rows for r in rows[p]}|{("BTCUSDT","metrics",r["date"]) for r in rows["BTC-USD"]})
    r4.parse=revised_parse
    data={};receipts=[]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i,(key,d,rec) in enumerate(pool.map(r4.fetch,keys),1):
            before=old_receipts[key]
            if "sha256" in before and rec.get("sha256")!=before["sha256"]:raise ValueError("VENDOR_BYTES_CHANGED")
            if key in PARSER_AUDIT:rec["normalization_audit"]=PARSER_AUDIT[key]
            data[key]=d;receipts.append(rec)
            if i%40==0:print("R4B_FILES",i,"/",len(keys),flush=True)
    funded={}
    for p,rs in rows.items():funded[p]=[v for row in rs if (v:=funding(row,r4.SYMBOLS[p],data)) is not None]
    oi_rows=[v for row in funded["BTC-USD"] if (v:=oi(row,data)) is not None]
    results={p:evaluate(rs,[("intercept",0),("price",6),("funding",8)],[("price","funding")]) for p,rs in funded.items()}
    btc_oi=evaluate(oi_rows,[("intercept",0),("price",6),("funding",8),("pre_oi",9),("post_oi",11)],[("funding","pre_oi"),("pre_oi","post_oi")])
    report={"scope":"SEPARATE_RETROSPECTIVE_STUDIES_NOT_BLIND","original_paired_gate":"BLOCKED_UNCHANGED","source_files":len(keys),"verified_files":sum(r["status"]=="VERIFIED" for r in receipts),"source_rows":sum(r.get("rows",0) for r in receipts),"source_sha256":r4.R3_SHA,"original_r4_sha256":PREVIOUS_SHA,"code_sha256":r4.sha(Path(__file__).read_bytes()),"protocol_sha256":r4.sha(Path(__file__).with_name("r4b_protocol.json").read_bytes()),"normalization":{"unsorted_files_reordered":sum(x["source_unsorted"] for x in PARSER_AUDIT.values()),"identical_duplicate_rows":sum(x["identical_duplicate_oi_rows"] for x in PARSER_AUDIT.values()),"conflicting_timestamps_removed":sum(len(x["conflicting_timestamps_excluded"]) for x in PARSER_AUDIT.values())},"funding":results,"btc_oi":btc_oi,"limitations":["prior sample coverage informed new separate protocol, no R4 model was fitted before this change","OI duplicate equality refers only to utilized OI field, not all vendor fields; conflicts excluded at timestamp, no imputation","publication times unverified; lag assumed, retrospective not blind","OI decline not direct forced liquidation measurement","BTC OI separate primary-only study without ETH replication","costs hypothetical; raw vendor ZIP not retained"],"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA"}
    full={**report,"source_receipts":receipts,"funded_rows":funded,"btc_oi_rows":oi_rows}
    out=Path(sys.argv[3]);out.write_text(json.dumps(full,indent=2,allow_nan=False))
    print("R4B_REPORT_SHA256="+r4.sha(out.read_bytes()),flush=True)
    print("R4B_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
