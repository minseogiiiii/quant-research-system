"""R5 monetary policy statement surprises, retrospective research only."""
import datetime as dt
import hashlib, io, json, math, statistics as st, sys
from pathlib import Path
from urllib.request import Request,urlopen
from concurrent.futures import ThreadPoolExecutor
from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel
import run_r3 as r3
R3_SHA="7cd397c46425b1cdeb6705a4de995760f66afc4a5b2cf93b384d023d83e4b27e"
URL="https://www.frbsf.org/wp-content/uploads/USMPD.xlsx?2026-12-04="
OLDER=tuple(dt.date.fromisoformat(x) for x in (
"2019-01-30","2019-03-20","2019-05-01","2019-06-19","2019-07-31","2019-09-18","2019-10-30","2019-12-11",
"2020-01-29","2020-04-29","2020-06-10","2020-07-29","2020-09-16","2020-11-05","2020-12-16"))
def sha(raw):return hashlib.sha256(raw).hexdigest()
def dateof(v,epoch):
    if isinstance(v,dt.datetime):return v.date()
    if isinstance(v,dt.date):return v
    if isinstance(v,(int,float)):return from_excel(v,epoch).date()
    if isinstance(v,str):
        for fmt in ("%Y-%m-%d","%Y-%m-%d %H:%M:%S","%m/%d/%Y","%Y%m%d"):
            try:return dt.datetime.strptime(v.strip(),fmt).date()
            except ValueError:pass
    raise ValueError("DATE_SCHEMA")
def numeric(v):
    if type(v) not in (int,float) or not math.isfinite(v):return None
    return float(v)
def workbook(raw,dates):
    w=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
    matches=[x for x in w.sheetnames if x.strip().lower()=="statements"]
    if len(matches)!=1:raise ValueError("STATEMENTS_SHEET:"+str(w.sheetnames))
    sheet=w[matches[0]];header=None;out={};missing={}
    for row in sheet.iter_rows(values_only=True):
        if header is None:
            names=[str(x).strip().upper() for x in row]
            if {"DATE","UST2Y","SP500"}<=set(names):
                header={x:names.index(x) for x in ("DATE","UST2Y","SP500")}
                print("R5_HEADER",json.dumps(names),flush=True)
            continue
        if row[header["DATE"]] is None:continue
        d=dateof(row[header["DATE"]],w.epoch)
        if d not in dates:continue
        if d in out or d in missing:raise ValueError("DUPLICATE_EVENT")
        rate=numeric(row[header["UST2Y"]]);stock=numeric(row[header["SP500"]])
        if rate is None or stock is None:missing[d]="MISSING_VALUE"
        else:out[d]=(rate,stock)
    if header is None:raise ValueError("HEADER_SCHEMA")
    for d in dates-set(out)-set(missing):missing[d]="NO_DATE"
    return out,{str(k):v for k,v in sorted(missing.items())},sheet.title
def read_macro(dates):
    with urlopen(Request(URL,headers={"User-Agent":"R5-academic-research/1.0"}),timeout=40) as res:
        if res.status!=200 or not res.geturl().startswith("https://www.frbsf.org/"):raise ValueError("SOURCE_HTTP")
        raw=res.read(3_000_001);final=res.geturl()
    if len(raw)>3_000_000 or not raw.startswith(b"PK"):raise ValueError("WORKBOOK_FORMAT")
    macro,missing,sheet=workbook(raw,dates)
    return macro,{"url":URL,"resolved_url":final,"sha256":sha(raw),"bytes":len(raw),"sheet":sheet,"columns":["Date","UST2Y","SP500"],"matched_dates":len(macro),"missing":missing,"retrieved_at":dt.datetime.now(dt.UTC).isoformat()}
def features(row,rate,stock):
    # Original x slots: event type indicators, signed shock, log volatility,
    # normalized shock and relative volume. Only FOMC, no constant event flags.
    base=row["x"][2:6]
    if len(base)!=4:raise ValueError("BASE_FEATURES")
    return {**row,"x":base+[rate,stock,rate*float(rate*stock>0)],"rate":rate,"stock":stock,"shock_class":("same_sign" if rate*stock>0 else "opposite_sign" if rate*stock<0 else "zero")}
def earlier(p,d):
    t=r3.event_ts(d,"FOMC")
    a=r3.features(r3.fetch(p,t),t)
    return {"date":str(d),"kind":"FOMC","time_utc":r3.core.timestamp(t),"x":r3.xvec("FOMC",a,a),**a}
def study(train,test):
    names=[("intercept",0),("price",4),("rate",5),("rate_equity",7)]
    result={"train_n":len(train),"validation_n":len(test),"targets":{},"descriptive":{}}
    for label,rs in (("development",train),("validation",test)):
        groups={}
        for category in ("same_sign","opposite_sign","zero"):
            g=[r for r in rs if r["shock_class"]==category]
            groups[category]={"n":len(g),"mean_initial_log_return":st.mean(r["shock"] for r in g) if g else None,"mean_post_return":st.mean(r["return"] for r in g) if g else None}
        result["descriptive"][label]={"correlation_rate_initial_shock":st.correlation([r["rate"] for r in rs],[r["shock"] for r in rs]),"correlation_equity_initial_shock":st.correlation([r["stock"] for r in rs],[r["shock"] for r in rs]),"groups":groups}
    for target in ("return","abs_return"):
        models={n:r3.fit(train,k,target) for n,k in names}
        preds={n:[max(0,r3.predict(m,r["x"])) if target=="abs_return" else r3.predict(m,r["x"]) for r in test] for n,m in models.items()}
        losses={n:[(p-r[target])**2 for p,r in zip(v,test,strict=True)] for n,v in preds.items()}
        out={"models":models,"mse":{n:st.mean(v) for n,v in losses.items()},"increments":{}}
        for a,b in (("price","rate"),("rate","rate_equity")):
            diff=[x-y for x,y in zip(losses[a],losses[b],strict=True)]
            out["increments"][b]={"vs":a,"relative_mse_improvement":st.mean(diff)/st.mean(losses[a]),"ci_bonferroni":r3.ci(test,diff,.05/4)}
        if target=="return":
            out["economics"]={}
            for label,c in r3.COSTS.items():
                flags={n:[p>(1+c)/(1-c)-1 for p in v] for n,v in preds.items()}
                flags["cash"]=[False]*len(test);flags["always"]=[True]*len(test)
                econ={};nets={}
                for n,v in flags.items():econ[n],nets[n]=r3.trade(test,v,c)
                for n in ("rate","rate_equity"):
                    delta=[b-a for a,b in zip(nets["price"],nets[n],strict=True)]
                    econ[n]["increment_vs_price"]=st.mean(delta);econ[n]["increment_ci95"]=r3.ci(test,delta)
                out["economics"][label]=econ
        result["targets"][target]=out
    return result
def smoke():
    from openpyxl import Workbook
    w=Workbook();s=w.active;s.title="Statements";s.append(["Date","UST2Y","SP500"])
    s.append([dt.date(2022,6,15),.05,-.7]);s.append([dt.date(2025,1,1),.1,1])
    b=io.BytesIO();w.save(b)
    d=dt.date(2022,6,15);m,missing,_=workbook(b.getvalue(),{d})
    assert m=={d:(.05,-.7)} and not missing
    row={"x":[0,0,.01,-2,1,0]}
    assert features(row,.1,-.5)["x"][-1]==0
    assert features(row,.1,.5)["x"][-1]==.1
    assert len(set(OLDER))==15
    print("R5_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=3:raise ValueError("ARGS")
    raw=Path(sys.argv[1]).read_bytes()
    if sha(raw)!=R3_SHA:raise ValueError("R3_DIGEST")
    prior=json.loads(raw)
    rows={p:[r for r in prior["products"][p]["rows"] if r["kind"]=="FOMC"] for p in r3.PRODUCTS}
    if any(len(v)!=32 for v in rows.values()):raise ValueError("R3_COVERAGE")
    dates=set(OLDER)|{dt.date.fromisoformat(r["date"]) for r in rows["BTC-USD"]}
    if len(dates)!=47 or max(dates)>=dt.date(2025,1,1):raise ValueError("SCOPE")
    macro,receipt=read_macro(dates)
    train_n=sum(d.year<2023 for d in macro);test_n=sum(d.year>=2023 for d in macro)
    print("R5_MACRO",json.dumps(receipt),flush=True)
    report={"scope":"RETROSPECTIVE_NOT_BLIND","code_sha256":sha(Path(__file__).read_bytes()),"protocol_sha256":sha(Path(__file__).with_name("r5_protocol.json").read_bytes()),"r3_input_sha256":R3_SHA,"macro_receipt":receipt,"macro_train_n":train_n,"macro_validation_n":test_n,"coverage_pass":train_n>=28 and test_n>=15,"products":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA","limitations":["USMPD published after study period, not historical live availability attestation; full workbook may include later traditional market values, only fixed dates extracted","UST2Y/SP500 sign proxy is not structural identification; initial 15m crypto response overlaps macro measurement window","post +30 to +120 includes press conference shocks; cannot isolate statement transmission","scheduled historical times assumed; candle open fill and costs hypothetical","2023-24 repeatedly inspected, no blind claim; small validation sample 16; correlated assets","vendor raw bytes not retained; source hash and joined derived rows recorded"]}
    joined={}
    if report["coverage_pass"]:
        r3.START=dt.date(2019,1,1)
        keys=[(p,d) for p in r3.PRODUCTS for d in OLDER if d in macro]
        with ThreadPoolExecutor(max_workers=4) as pool:
            for (p,d),r in zip(keys,pool.map(lambda x:earlier(*x),keys),strict=True):rows[p].append(r)
        for p,rs in rows.items():
            a=[]
            for row in sorted(rs,key=lambda x:x["date"]):
                d=dt.date.fromisoformat(row["date"])
                if d in macro:a.append(features(row,*macro[d]))
            train=[r for r in a if r["date"]<"2023"];test=[r for r in a if r["date"]>="2023"]
            if len(train)!=train_n or len(test)!=test_n:raise ValueError("JOIN_COVERAGE")
            joined[p]=a;report["products"][p]=study(train,test)
            print("R5_PRODUCT_COMPLETE",p,flush=True)
    report["new_crypto_windows"]=len(r3.RECEIPTS);report["new_crypto_rows"]=sum(r["rows"] for r in r3.RECEIPTS)
    full={**report,"joined_rows":joined,"new_crypto_receipts":r3.RECEIPTS}
    out=Path(sys.argv[2]);out.write_text(json.dumps(full,indent=2,allow_nan=False))
    print("R5_REPORT_SHA256="+sha(out.read_bytes()),flush=True)
    print("R5_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
