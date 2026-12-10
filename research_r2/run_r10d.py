"""R10D continuous carry, no orders; reuse exact R10C ledger plus mark boundary bars."""
import calendar,datetime as dt,json,math,statistics as st,sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import run_r10 as a
import run_r10b as b
SHA="523981c4ae17ffe3611108605a334c107fd551691ceff59682d175ce4c9a8d25"
RATES={2021:[.08,.04,.03,.02,.02,.04,.05,.05,.04,.05,.05,.06],2022:[.15,.33,.44,.76,.98,1.49,2.23,2.63,3.13,3.72,4.15,4.25],2023:[4.54,4.65,4.69,4.92,5.14,5.16,5.25,5.30,5.32,5.34,5.27,5.24],2024:[5.22,5.24,5.24,5.24,5.25,5.24,5.20,5.05,4.72,4.51,4.42,4.27]}
def month_yield(m,seconds):
    y,mo=map(int,m.split("-"));d=RATES[y][mo-1]/100
    return d*365/(360-90*d)*seconds/(365*86400)
def fetch_mark(job):
    s,m,r,old=job
    name=f"{s}-1h-{m}.zip"
    url=a.ROOT+f"futures/um/monthly/markPriceKlines/{s}/1h/{name}"
    raw,h=b.verified(url,r["monthly_sha256"]);lo,hi=a.bounds(m)
    if r["daily"]:
        v,meta=b.scan(raw,lo,hi)
        if meta["conflicting_hours"] or meta["duplicate_rows"]:raise ValueError("MARK_CONFLICT")
        for d in r["daily"]:
            raw2,h2=b.verified(d["url"],d["sha256"]);start=a.epoch(d["date"]);dv,dm=b.scan(raw2,start,start+86400)
            if len(dv)!=24 or dm["invalid_rows"] or dm["duplicate_rows"] or dm["missing_hours"]:raise ValueError("DAILY_GRID")
            if any(v[t]!=p for t,p in dv.items() if t in v):raise ValueError("DAILY_PARITY")
            missing=set(dv)-set(v)
            if len(missing)!=d["hours"]:raise ValueError("DAILY_RECOVERY")
            v.update({t:dv[t] for t in missing})
        v={t:tuple(map(float,z)) for t,z in v.items()}
    else:v=a.decode(raw,"mark",m)
    if sorted(v)!=list(range(lo,hi,a.H)):raise ValueError("MARK_GRID")
    if [row[0] for row in old["mark"]]!=list(range(lo+a.H,hi,a.H)):raise ValueError("OLD_GRID")
    if any(v[t][:2]!=(o,h) for t,o,h in old["mark"]):raise ValueError("MARK_PARITY")
    return s,m,[lo,v[lo][0],v[lo][1]],{"symbol":s,"month":m,"sha256":r["monthly_sha256"],"daily_reused":r["daily"],"verified_overlap_hours":len(old["mark"])}
def resize(q,margin,ref,S,F,c):
    E=q*S+margin+q*(ref-F)
    if E<=0:raise ValueError("EQUITY")
    k=.4*c*(S+F)
    target=(.4*E+k*q)/(S+k) if .4*E>=q*S else (.4*E-k*q)/(S-k)
    fee=c*abs(target-q)*(S+F)
    new=E-fee-target*S
    if target<=0 or new<=0 or not math.isclose(target*S,.4*(E-fee),rel_tol=1e-11):raise ValueError("RESIZE")
    return target,new,F,fee,abs(target-q)*(S+F),E
def path(ms,ledger,first,name,c):
    q=0.;margin=1.;ref=0.;fees=0.;fund=0.;basis=0.;turn=0.;last_equity=1.;minratio=math.inf;minbuffer=math.inf
    oldS=None;oldF=None;months=[];trades=[];count=0;breach=None
    for i,m in enumerate(ms):
        z=ledger[m];lo,hi=a.bounds(m);start=lo+a.H if i==0 else lo;end=hi-a.H if i==len(ms)-1 else hi
        marks={t:(o,h) for t,o,h in [first[m],*z["mark"]]}
        rates={t:v for t,v,rt in z["funding"]}
        if sorted(marks)!=list(range(lo,hi,a.H)) or sorted(rates)!=list(range(lo,hi,8*a.H)):raise ValueError("PATH_GRID")
        # Each hour before final exit. Rebalance at month 01, after boundary funding and margin check.
        mf=0.;mc=0.;mb=0.
        for t in range(start,end,a.H):
            if t==lo+a.H and (i==0 or name=="monthly" or name=="quarterly" and int(m[-2:]) in (1,4,7,10)):
                S,F=z["spot_entry"],z["perp_entry"]
                if q:
                    pre=margin+q*(ref-marks[t][0]);buf=pre-.05*q*marks[t][0]
                    if buf<=0:
                        breach=t;break
                before_q=q
                nq,nm,nref,fee,notional,E=resize(q,margin,ref,S,F,c)
                if oldS is not None:mb+=q*((S-oldS)-(F-oldF))
                q,margin,ref=nq,nm,nref
                oldS,oldF=S,F
                fees+=fee;mc+=fee;turn+=notional/E
                trades.append({"t":t,"q_before":before_q,"q_after":q,"equity_before":E,"margin_after":margin,"fee":fee,"spot":S,"perp":F})
            if q<=0:raise ValueError("NO_POSITION")
            o,h=marks[t];payment=q*o*rates.get(t,0.)
            worst=margin+min(payment,0.)+q*(ref-h);notional=q*h
            ratio=worst/notional;buffer=worst-.05*notional
            minratio=min(minratio,ratio);minbuffer=min(minbuffer,buffer)
            if buffer<=0:breach=t;break
            margin+=payment;fund+=payment;mf+=payment;count+=int(t in rates)
        if breach is not None:break
        S,F=z["spot_exit"],z["perp_exit"]
        # Month marks at last day 23:00, before the last hourly period in nonfinal months.
        # To align accounting at these marks, remove the last-hour payment (none, 23:00 never settles).
        mb+=q*((S-oldS)-(F-oldF));oldS,oldF=S,F
        equity=q*S+margin+q*(ref-F)
        if i==len(ms)-1:
            o=marks[end][0];worst=margin+q*(ref-o);notional=q*o
            minratio=min(minratio,worst/notional);minbuffer=min(minbuffer,worst-.05*notional)
            if worst<=.05*notional:breach=end;break
            fee=c*q*(S+F);fees+=fee;mc+=fee;turn+=q*(S+F)/equity;equity-=fee
        basis+=mb
        if not math.isclose(equity-last_equity,mf+mb-mc,abs_tol=1e-9):raise ValueError("MONTH_LEDGER")
        months.append({"month":m,"equity":equity,"net_return":equity/last_equity-1,"funding":mf,"basis":mb,"fees":mc,"q":q})
        last_equity=equity
    base={"status":"BLOCKED_MARGIN_PROXY" if breach is not None else "EVALUATED","breach_utc":breach,"min_margin_ratio":minratio,"min_buffer_initial_capital":minbuffer,"funding_payment_count":count,"completed_months":len(months),"resize_count":len(trades),"months":months,"trades":trades}
    if breach is not None:return base
    if not math.isclose(last_equity-1,fund+basis-fees,abs_tol=1e-9):raise ValueError("TOTAL_LEDGER")
    # Benchmark spans from initial entry to final exit using consecutive month-end marks.
    prev=a.bounds(ms[0])[0]+a.H;cash=1.;excess=[];yr={}
    for row in months:
        m=row["month"];t=a.bounds(m)[1]-a.H
        # First/last periods omit initial/final hours; allocate boundary hour to next month approximately.
        v=month_yield(m,t-prev);prev=t;cash*=1+v
        row["cash_proxy_return"]=v;row["excess"]=row["net_return"]-v;excess.append(row["excess"])
    for y in sorted({m[:4] for m in ms}):
        g=[r for r in months if r["month"][:4]==y]
        yr[y]={"carry":math.prod(1+r["net_return"] for r in g)-1,"cash_proxy":math.prod(1+r["cash_proxy_return"] for r in g)-1}
        yr[y]["excess"]=yr[y]["carry"]-yr[y]["cash_proxy"]
    base.update(cumulative=last_equity-1,cash_proxy_cumulative=cash-1,excess_cumulative=last_equity-cash,mean_monthly_excess=st.mean(excess),excess_ci95=a.ci(excess),year=yr,funding_income=fund,basis_pnl=basis,fees=fees,turnover=turn,positive_months=sum(r["net_return"]>0 for r in months),worst_month=min(r["net_return"] for r in months))
    return base
def smoke():
    q,m,r,f,n,e=resize(0,1,0,100,100,.0025)
    assert math.isclose(q*100,.4*(1-f))
    q2,m2,r2,f2,n2,e2=resize(q,m,r,100,100,.0025)
    assert math.isclose(q,q2) and abs(f2)<1e-12
    q3,m3,r3,f3,n3,e3=resize(q,m,r,200,200,.0025)
    assert q3<q and math.isclose(q3*200,.4*(e3-f3))
    print("R10D_SMOKE_PASS",flush=True)
def main():
    smoke()
    if sys.argv[1:]==["--self-test"]:return
    if len(sys.argv)!=3:raise ValueError("ARGS")
    raw=Path(sys.argv[1]).read_bytes()
    if a.sha(raw)!=SHA:raise ValueError("INPUT_SHA")
    src=json.loads(raw)
    if not src["coverage_pass"] or src["execution_authorized"] or len(src["receipts"])!=384:raise ValueError("SCOPE")
    lookup={(r["symbol"],r["month"]):r for r in src["receipts"] if r["kind"]=="mark"}
    jobs=[(s,m,lookup[s,m],src["ledger_inputs"][s][m]) for s in a.SYMS for m in a.MONTHS]
    first={s:{} for s in a.SYMS};receipts=[]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i,(s,m,v,r) in enumerate(pool.map(fetch_mark,jobs),1):
            first[s][m]=v;receipts.append(r)
            if i%24==0:print("R10D_MARK",i,flush=True)
    report={"scope":"RETROSPECTIVE_CONTINUOUS_CARRY_NOT_BLIND","input_sha256":SHA,"protocol_sha256":a.sha(Path(__file__).with_name("r10d_protocol.json").read_bytes()),"code_sha256":a.sha(Path(__file__).read_bytes()),"mark_archives":len(receipts),"verified_overlap_hours":sum(r["verified_overlap_hours"] for r in receipts),"recovered_first_hours":sum(len(v) for v in first.values()),"benchmark_source":"https://fred.stlouisfed.org/data/tb3ms","tb3ms_monthly_rates_percent":RATES,"products":{},"execution_authorized":False,"alpha_status":"NO_CONFIRMED_EXECUTABLE_ALPHA"}
    detail={}
    for s in a.SYMS:
        report["products"][s]={};detail[s]={}
        for part,ms in (("development",a.MONTHS[:24]),("validation",a.MONTHS[24:])):
            report["products"][s][part]={};detail[s][part]={}
            for bp in (0,10,25,47):
                vals={n:path(ms,src["ledger_inputs"][s],first[s],n,bp/10000) for n in ("fixed","quarterly","monthly")}
                detail[s][part][str(bp)]=vals
                report["products"][s][part][str(bp)]={n:{k:v for k,v in z.items() if k not in ("months","trades")} for n,z in vals.items()}
    out=Path(sys.argv[2]);out.write_text(json.dumps({**report,"first_mark_hours":first,"mark_receipts":receipts,"paths":detail},separators=(",",":"),allow_nan=False))
    print("R10D_REPORT_SHA256="+a.sha(out.read_bytes()),flush=True)
    print("R10D_AGGREGATE="+json.dumps(report,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
