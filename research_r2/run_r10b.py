"""R10B coverage diagnostics only: no pricing outcomes or strategy evaluation."""
import csv,datetime as dt,io,json,math,sys,zipfile
from collections import Counter
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError,URLError
from concurrent.futures import ThreadPoolExecutor
import run_r10 as a
H=3600
def verified(url,expected=None):
    b=a.get(url,2_000_000);d=a.sha(b)
    c=a.get(url+".CHECKSUM",2000).decode("ascii").split()
    if len(c)!=2 or c[0].lower()!=d or c[1].lstrip("*")!=url.rsplit("/",1)[-1]:raise ValueError("CHECKSUM")
    if expected is not None and d!=expected:raise ValueError("SOURCE_CHANGED")
    return b,d
def scan(raw,lo,hi):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        m=z.infolist()
        if len(m)!=1 or m[0].is_dir() or m[0].file_size>4_000_000:raise ValueError("ZIP_SCHEMA")
        rows=list(csv.reader(io.StringIO(z.read(m[0]).decode("utf-8-sig"))))
    if rows and not rows[0][0].isdigit():
        if rows[0][0].lower().replace("_","")!="opentime":raise ValueError("HEADER")
        rows=rows[1:]
    good={};bad=[];conflicts=set();duplicates=0
    for row in rows:
        if len(row)!=12:raise ValueError("WIDTH")
        ms=int(row[0]);t=ms//1000;cl=int(row[6])
        prices=tuple(Decimal(x) for x in row[1:5])
        if not all(x.is_finite() for x in prices) or not 0<prices[2]<=min(prices[0],prices[3])<=max(prices[0],prices[3])<=prices[1]:raise ValueError("OHLC")
        reasons=[]
        if ms%3600000:reasons.append("OPEN_NOT_HOUR")
        if cl!=ms+3599999:reasons.append("CLOSE_NOT_FULL_HOUR")
        if not lo<=t<hi:reasons.append("OUTSIDE_WINDOW")
        if reasons:
            bad.append({"open_ms":ms,"close_ms":cl,"reasons":reasons});continue
        if t in good:
            duplicates+=1
            if good[t]!=prices:conflicts.add(t)
        else:good[t]=prices
    for t in conflicts:good.pop(t,None)
    missing=sorted(set(range(lo,hi,H))-set(good))
    return good,{"source_rows":len(rows),"strict_valid_unique_hours":len(good),"invalid_rows":bad,"duplicate_rows":duplicates,"conflicting_hours":sorted(conflicts),"missing_hours":missing}
def date(t):return dt.datetime.fromtimestamp(t,dt.UTC).date().isoformat()
def audit(rec):
    s,k,m=rec["symbol"],rec["kind"],rec["month"]
    out={"symbol":s,"kind":k,"month":m,"monthly_sha256":rec["sha256"],"daily_attempts":[]}
    try:
        b,d=verified(rec["url"],rec["sha256"]);lo,hi=a.bounds(m)
        good,meta=scan(b,lo,hi);out["monthly_scan"]=meta
        days=sorted({date(t) for t in meta["missing_hours"]}|{date(x["open_ms"]//1000) for x in meta["invalid_rows"] if lo<=x["open_ms"]//1000<hi})
        if len(days)>31:raise ValueError("DAY_SCOPE")
        remaining=set(meta["missing_hours"]);recovered=set()
        for day in days:
            prefix="spot" if k=="spot" else "futures/um";typ="klines" if k=="spot" else "markPriceKlines"
            url=a.ROOT+f"{prefix}/daily/{typ}/{s}/1h/{s}-1h-{day}.zip"
            drec={"date":day,"url":url}
            try:
                raw,dig=verified(url);start=a.epoch(day);v,stats=scan(raw,start,start+86400)
                same=all(good[t]==p for t,p in v.items() if t in good)
                strict=len(v)==24 and not stats["invalid_rows"] and not stats["duplicate_rows"]
                fill=remaining&set(v) if strict and same else set()
                remaining-=fill;recovered|=fill
                drec.update(sha256=dig,strict_full_day=strict,overlap_ohlc_agrees=same,missing_hours=stats["missing_hours"],invalid_rows=stats["invalid_rows"],recovered_hours=sorted(fill))
            except (ValueError,HTTPError,URLError,TimeoutError,zipfile.BadZipFile,IndexError) as e:drec["error"]=str(e)[:150]
            out["daily_attempts"].append(drec)
        out.update(recovered_hours=sorted(recovered),remaining_missing_hours=sorted(remaining),status="FULL_GRID_RECONSTRUCTABLE" if not remaining and all(x.get("strict_full_day") and x.get("overlap_ohlc_agrees") for x in out["daily_attempts"]) else "UNRESOLVED")
    except (ValueError,HTTPError,URLError,TimeoutError,zipfile.BadZipFile,IndexError) as e:out.update(status="AUDIT_ERROR",error=str(e)[:150])
    return out
def smoke():
    lo=a.epoch("2021-01-01");b=io.BytesIO()
    with zipfile.ZipFile(b,"w") as z:z.writestr("x.csv",f"{lo*1000},100,101,99,100,1,{lo*1000+3599999},1,1,1,1,0\n")
    g,m=scan(b.getvalue(),lo,lo+2*H);assert len(g)==1 and m["missing_hours"]==[lo+H]
    print("R10B_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=3:raise ValueError("ARGS")
    raw=Path(sys.argv[1]).read_bytes()
    if a.sha(raw)!="2006e0ef244e13e9b15b4294512d167e755a799fec57417bd16c4f6db17a6f67":raise ValueError("INPUT_DIGEST")
    p=json.loads(raw)
    if p["coverage_pass"] or p["products"] or len(p["rejected"])!=20:raise ValueError("SCOPE")
    with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(audit,p["rejected"]))
    report={"scope":"DATA_DIAGNOSTICS_ONLY","original_gate":"BLOCKED_UNCHANGED","files":len(rows),"status_counts":dict(Counter(x["status"] for x in rows)),"monthly_missing_hours":sum(len(x.get("monthly_scan",{}).get("missing_hours",[])) for x in rows),"daily_recovered_hours":sum(len(x.get("recovered_hours",[])) for x in rows),"remaining_missing_hours":sum(len(x.get("remaining_missing_hours",[])) for x in rows),"invalid_row_reasons":dict(Counter(reason for x in rows for b in x.get("monthly_scan",{}).get("invalid_rows",[]) for reason in b["reasons"])),"rows":rows,"execution_authorized":False,"no_strategy_evaluation":True,"limitations":["No imputation, no vendor outage inference from missing data alone; daily full grid plus exact overlap required. No original gate relaxation. No prices or performance exported."]}
    out=Path(sys.argv[2]);out.write_text(json.dumps(report,indent=2,allow_nan=False))
    print("R10B_REPORT_SHA256="+a.sha(out.read_bytes()),flush=True)
    print("R10B_AGGREGATE="+json.dumps({k:v for k,v in report.items() if k!="rows"},separators=(",",":")),flush=True)
if __name__=="__main__":main()
