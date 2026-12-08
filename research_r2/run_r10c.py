"""R10C endpoint-only cash-and-carry. Preserve R10 full-grid failure."""
import json,math,statistics as st,sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import run_r10 as a
import run_r10b as b
OLD="2006e0ef244e13e9b15b4294512d167e755a799fec57417bd16c4f6db17a6f67"
DIAG="e9e86ee505151a2647ff7e4c3f14e5818a2cb4f1b0fcefa15175c27f708466e6"
def load(path,digest):
    raw=Path(path).read_bytes()
    if a.sha(raw)!=digest:raise ValueError("INPUT_DIGEST")
    return json.loads(raw)
def repair(rec,diag):
    key=(rec["symbol"],rec["kind"],rec["month"]);s,k,m=key
    receipt={"symbol":s,"kind":k,"month":m,"monthly_sha256":rec["sha256"],"daily":[]}
    try:
        raw,dig=b.verified(rec["url"],rec["sha256"])
        if rec["status"]=="PASS":
            v=a.decode(raw,k,m)
            if len(v)!=rec["rows"]:raise ValueError("ROW_COUNT_CHANGED")
        else:
            if diag is None or k not in ("spot","mark"):raise ValueError("REPAIR_SCOPE")
            lo,hi=a.bounds(m);v,meta=b.scan(raw,lo,hi)
            if meta!=diag["monthly_scan"]:raise ValueError("DIAGNOSTIC_CHANGED")
            if meta["conflicting_hours"] or meta["duplicate_rows"]:raise ValueError("DUPLICATES")
            if k=="spot":
                if diag["status"]!="UNRESOLVED" or set(meta["missing_hours"])!=set(diag["remaining_missing_hours"]):raise ValueError("SPOT_DIAG")
                if lo+a.H not in v or hi-a.H not in v:raise ValueError("SPOT_ENDPOINT")
                receipt["spot_missing_hours"]=meta["missing_hours"]
            else:
                if diag["status"]!="FULL_GRID_RECONSTRUCTABLE":raise ValueError("MARK_DIAG")
                recovered=set()
                for d in diag["daily_attempts"]:
                    if not d["strict_full_day"] or not d["overlap_ohlc_agrees"]:raise ValueError("DAILY_DIAG")
                    rr,dh=b.verified(d["url"],d["sha256"]);start=a.epoch(d["date"]);dv,dm=b.scan(rr,start,start+86400)
                    if len(dv)!=24 or dm["invalid_rows"] or dm["duplicate_rows"] or dm["missing_hours"]:raise ValueError("DAILY_GRID")
                    if any(v[t]!=p for t,p in dv.items() if t in v):raise ValueError("DAILY_OVERLAP")
                    fill=set(dv)-set(v)
                    if fill!=set(d["recovered_hours"]):raise ValueError("DAILY_RECOVERY_SET")
                    for t in fill:v[t]=dv[t]
                    recovered|=fill
                    receipt["daily"].append({"date":d["date"],"url":d["url"],"sha256":dh,"hours":len(fill)})
                if recovered!=set(diag["recovered_hours"]) or sorted(v)!=list(range(lo,hi,a.H)):raise ValueError("MARK_GRID")
            v={t:tuple(map(float,p)) for t,p in v.items()}
        receipt.update(status="PASS",rows=len(v));return key,v,receipt
    except Exception as e:
        receipt.update(status="REJECT",reason=type(e).__name__+":"+str(e)[:180]);return key,None,receipt
def smoke():
    a.smoke()
    print("R10C_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=4:raise ValueError("ARGS")
    old=load(sys.argv[1],OLD);diag=load(sys.argv[2],DIAG)
    if old["coverage_pass"] or old["products"] or not diag["no_strategy_evaluation"]:raise ValueError("PREVIOUS_GATE")
    lookup={(r["symbol"],r["kind"],r["month"]):r for r in diag["rows"]}
    if len(lookup)!=20 or len(old["receipts"])!=384:raise ValueError("SCOPE")
    keys={(s,k,m) for s in a.SYMS for k in a.KINDS for m in a.MONTHS}
    if {(r["symbol"],r["kind"],r["month"]) for r in old["receipts"]}!=keys:raise ValueError("RECEIPT_SCOPE")
    data={};receipts=[]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i,(key,v,rec) in enumerate(pool.map(lambda r:repair(r,lookup.get((r["symbol"],r["kind"],r["month"]))),old["receipts"]),1):
            data[key]=v;receipts.append(rec)
            if i%48==0:print("R10C_FILES",i,flush=True)
    gate=all(v is not None for v in data.values())
    if gate:
        for s in a.SYMS:
            for m in a.MONTHS:
                lo,hi=a.bounds(m);S=data[s,"spot",m]
                if lo+a.H not in S or hi-a.H not in S:raise ValueError("ENDPOINT")
    report={"scope":"RETROSPECTIVE_ENDPOINT_SETTLEMENT_NOT_BLIND","original_full_grid_gate":"BLOCKED_UNCHANGED","protocol_sha256":a.sha(Path(__file__).with_name("r10c_protocol.json").read_bytes()),"code_sha256":a.sha(Path(__file__).read_bytes()),"source_report_sha256":[OLD,DIAG],"monthly_files":len(receipts),"admitted_files":sum(r["status"]=="PASS" for r in receipts),"recovered_mark_hours":sum(d["hours"] for r in receipts for d in r["daily"]),"spot_missing_hours":sum(len(r.get("spot_missing_hours",[])) for r in receipts),"rejected":[r for r in receipts if r["status"]!="PASS"],"coverage_pass":gate,"products":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA","limitations":["spot endpoint settlement only; 38 missing spot hours not imputed; no full intraday portfolio risk","mark reconstruction same vendor, no independent source; hourly high proxy with fixed 5% margin threshold; actual liquidation not modeled","funding mark open approximates settlement notional; no actual fills, historical fees, tax, credit, USDT risk or cash yield","2023-24 reused, not blind; historical venue access not assessed"]}
    details={};evidence={}
    if gate:
        for s in a.SYMS:
            allrates={t:r for m in a.MONTHS for t,r in data[s,"funding",m].items()}
            details[s]={};evidence[s]={};results={}
            for m in a.MONTHS:
                lo,hi=a.bounds(m);S,F,M,R=(data[s,k,m] for k in a.KINDS)
                entry=lo+a.H;exit=hi-a.H
                evidence[s][m]={"spot_entry":S[entry][0],"spot_exit":S[exit][0],"perp_entry":F[entry][0],"perp_exit":F[exit][0],"mark":[[t,M[t][0],M[t][1]] for t in range(entry,exit+a.H,a.H)],"funding":[[t,*v] for t,v in sorted(R.items())]}
            for bp in (0,10,25,47):
                monthly=[]
                for m in a.MONTHS:
                    z=a.month_result(m,{k:data[s,k,m] for k in a.KINDS},bp/10000)
                    t=z["entry"];past=[r[0] for k,r in allrates.items() if t-7*24*a.H<=k<t-a.H]
                    pred=sum(past)*(a.bounds(m)[1]-a.bounds(m)[0])/(7*24*a.H) if len(past)>=20 else None
                    z.update(prior_funding_projection=pred,conditional_active=pred is not None and pred>4*.0025,break_even_fee_bps=10000*(z["funding_income"]+z["basis_pnl"])/(z["qty"]*(z["spot_entry"]+z["spot_exit"]+z["perp_entry"]+z["perp_exit"])))
                    monthly.append(z)
                details[s][str(bp)]=monthly
                results[str(bp)]={part:{n:a.summarize(g,n=="conditional") for n in ("always","conditional")} for part,g in (("development",monthly[:24]),("validation",monthly[24:]))}
            report["products"][s]=results
            print("R10C_PRODUCT",s,flush=True)
    out=Path(sys.argv[3]);out.write_text(json.dumps({**report,"receipts":receipts,"monthly_rows":details,"ledger_inputs":evidence},separators=(",",":"),allow_nan=False))
    print("R10C_REPORT_SHA256="+a.sha(out.read_bytes()),flush=True)
    print("R10C_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
