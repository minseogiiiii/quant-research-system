"""R7B: independent ALFRED as-of actual checks. Historical only, aggregate results only."""
import csv, datetime as dt, io, json, math, sys, time
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
import run_r7 as r7
r3=r7.r3
SERIES={"CPI":"CPIAUCNS","NFP":"PAYEMS"}
ANCHORS={("2022-09-13","CPI"):Decimal("8.3"),("2022-09-02","NFP"):Decimal("315")}
BASE="https://alfred.stlouisfed.org/graph/alfredgraph.csv"
def prevmonth(d,n=1):
    y,m=divmod(d.year*12+d.month-1-n,12)
    return dt.date(y,m+1,1)
def actual_at(kind,v,previous,d):
    current=prevmonth(d)
    earlier=prevmonth(d,13 if kind=="CPI" else 2)
    if current in previous:raise ValueError("REFERENCE_ALREADY_PRESENT_DAY_BEFORE")
    if current not in v or earlier not in v:raise ValueError("VINTAGE_REFERENCE_MISSING")
    if kind=="CPI":
        if min(v[current],v[earlier])<=0:raise ValueError("INDEX_VALUE")
        return (100*(v[current]/v[earlier]-1)).quantize(Decimal(".1"),rounding=ROUND_HALF_UP)
    return v[current]-v[earlier]
def parse_csv(raw,series,dates):
    rows=csv.reader(io.StringIO(raw.decode("utf-8-sig")))
    header=next(rows)
    expected=[series+"_"+d.strftime("%Y%m%d") for d in dates]
    if len(header)!=len(dates)+1 or header[0].lower() not in ("observation_date","date") or header[1:]!=expected:raise ValueError("VINTAGE_HEADER")
    out={d:{} for d in dates};seen=set()
    for row in rows:
        if len(row)!=len(header):raise ValueError("CSV_WIDTH")
        obs=dt.date.fromisoformat(row[0])
        if obs.day!=1 or obs in seen:raise ValueError("OBS_DATE")
        seen.add(obs)
        for d,s in zip(dates,row[1:],strict=True):
            if s.strip() in ("",".","NA"):continue
            v=Decimal(s)
            if not v.is_finite():raise ValueError("NUMERIC")
            if obs>d:raise ValueError("FUTURE_OBSERVATION")
            out[d][obs]=v
    return out
def get_batch(kind,days):
    series=SERIES[kind]
    dates=sorted({d-dt.timedelta(days=1) for d in days}|set(days))
    if len(dates)>12:raise ValueError("BATCH_SIZE")
    q=urlencode({"id":",".join([series]*len(dates)),"vintage_date":",".join(map(str,dates)),"cosd":str(prevmonth(min(days),13)),"coed":str(prevmonth(max(days)))})
    url=BASE+"?"+q
    raw=r7.get(url,2_000_000)
    data=parse_csv(raw,series,dates)
    result={};rejected={}
    for d in days:
        try:result[str(d),kind]=actual_at(kind,data[d],data[d-dt.timedelta(days=1)],d)
        except ValueError as exc:rejected[str(d),kind]=str(exc)
    return result,rejected,{"series":series,"dates":list(map(str,dates)),"url":url,"sha256":r7.sha(raw),"bytes":len(raw),"vintage_header_verified":True}
def smoke():
    d=dt.date(2022,9,2)
    c=prevmonth(d);p=prevmonth(d,2)
    assert actual_at("NFP",{c:Decimal(150315),p:Decimal(150000)},{p:Decimal(150000)},d)==315
    try:actual_at("NFP",{c:Decimal(150315),p:Decimal(150000)},{c:Decimal(1)},d)
    except ValueError:pass
    else:raise AssertionError("not first reference")
    d=dt.date(2022,9,13)
    assert actual_at("CPI",{prevmonth(d):Decimal("108.3"),prevmonth(d,13):Decimal(100)},{},d)==Decimal("8.3")
    print("R7B_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=3:raise ValueError("ARGS")
    raw=Path(sys.argv[1]).read_bytes()
    if r7.sha(raw)!=r7.R3_SHA:raise ValueError("R3_DIGEST")
    prior=json.loads(raw)
    rows={p:[r for r in prior["products"][p]["rows"] if r["kind"] in SERIES] for p in r3.PRODUCTS}
    events={(r["date"],r["kind"]):dt.datetime.fromisoformat(r["time_utc"]).timestamp() for r in rows["BTC-USD"]}
    if len(events)!=96:raise ValueError("SCOPE")
    source=r7.get(r7.URL,5_000_000)
    if r7.sha(source)!="3000f7da8b2e18be1be316f8b5b4bc9d017302a3d5ad3b117d3f0e9dbe952128":raise ValueError("SOURCE_CHANGED")
    matches,issues,units=r7.snapshot(source,events)
    if units!={"CPI":["%"],"NFP":["K"]}:raise ValueError("UNITS_CHANGED")
    actual={};rejected={};receipts=[]
    # A maximum of 16 ALFRED requests, sequential and spaced; do not retry 403.
    for kind in SERIES:
        days=sorted(dt.date.fromisoformat(d) for d,k in events if k==kind)
        for i in range(0,len(days),6):
            group=days[i:i+6]
            try:
                v,b,rec=get_batch(kind,group);actual.update(v);rejected.update(b);receipts.append(rec)
            except (ValueError,HTTPError,URLError,TimeoutError) as exc:
                for d in group:rejected[str(d),kind]=("HTTP_"+str(exc.code) if isinstance(exc,HTTPError) else type(exc).__name__+":"+str(exc)[:100])
            time.sleep(1.0)
    anchor_checks={k:actual.get(k)==v for k,v in ANCHORS.items()}
    # Independently known BLS first-print anchors; source's declared K can encode 315 or 315000.
    nfp_anchor=matches.get(("2022-09-02","NFP"))
    nfp_scale=None
    if nfp_anchor:
        scales=[s for s in (Decimal(1),Decimal(".001")) if Decimal(str(nfp_anchor[0]))*s==ANCHORS["2022-09-02","NFP"]]
        if len(scales)==1:nfp_scale=scales[0]
    verified={}
    for k,v in matches.items():
        if k not in actual:continue
        a,f,u,ref=v
        scale=Decimal(1) if k[1]=="CPI" else nfp_scale
        if scale is None or Decimal(str(a))*scale!=actual[k]:
            rejected[k]="VINTAGE_ACTUAL_MISMATCH";continue
        verified[k]=(float(actual[k]),float(Decimal(str(f))*scale))
    cov=r7.coverage(verified)
    gate=all(anchor_checks.values()) and all(n>=20 for v in cov.values() for n in v.values())
    reasons={}
    for v in list(issues.values())+list(rejected.values()):reasons[v]=reasons.get(v,0)+1
    report={"scope":"RETROSPECTIVE_EXPLORATORY_ONLY","prior_r7_gate":"BLS_HTTP403_UNCHANGED","source_sha256":r7.sha(source),"protocol_sha256":r7.sha(Path(__file__).with_name("r7b_protocol.json").read_bytes()),"alfred_receipts":receipts,"source_matches":len(matches),"vintage_actuals":len(actual),"verified_actuals":len(verified),"coverage":cov,"anchor_checks":{d+"/"+k:v for (d,k),v in anchor_checks.items()},"coverage_pass":gate,"reasons":reasons,"products":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA","limitations":["ALFRED day-resolution as-of data, no intraday availability attestation","actual from same-day vintage; previous day target absent; not direct BLS release replay except two anchor values","third-party consensus cutoff and source reference-period label not independently attested","reused 2023-24 retrospective data; no new prices requested","no raw consensus records or individual forecasts redistributed","coverage and provenance do not qualify for live or blind promotion"]}
    if gate:
        for p,rs in rows.items():report["products"][p]=r7.study(rs,verified)
    out=Path(sys.argv[2]);out.write_text(json.dumps(report,indent=2,allow_nan=False))
    print("R7B_REPORT_SHA256="+r7.sha(out.read_bytes()),flush=True)
    print("R7B_AGGREGATE="+json.dumps({k:v for k,v in report.items() if k!="alfred_receipts"},separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
