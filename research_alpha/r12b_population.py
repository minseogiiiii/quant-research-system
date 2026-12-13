"""Date-bounded historical status-page declared-incident enumeration."""
import json,pathlib,hashlib,time,re,datetime as dt,calendar,urllib.error
from collections import Counter
from r12_source import get
HERE=pathlib.Path(__file__).resolve().parent
P=HERE/"r12b_population_protocol.json"
HOSTS=("status.solana.com","status.coinbase.com")
ANCHOR={"status.solana.com":"n5kcgs8dl9pj","status.coinbase.com":"qlpwww1zsm2y"}
def monthnum(v):
    if isinstance(v,int) and not isinstance(v,bool) and 1<=v<=12:return v
    if isinstance(v,str):
        if v.isdigit() and 1<=int(v)<=12:return int(v)
        for i in range(1,13):
            if v.strip().lower() in (calendar.month_name[i].lower(),calendar.month_abbr[i].lower()):return i
    raise ValueError("unrecognized month field")
def parse(raw,quarter):
    obj=json.loads(raw)
    if not isinstance(obj,dict) or not isinstance(obj.get("months"),list):raise ValueError("missing months array")
    y,q=int(quarter[:4]),int(quarter[-1])
    expected={(y,m) for m in range(3*q-2,3*q+1)}
    seen=set();rows=[];counts={};empty=0
    for m in obj["months"]:
        if not isinstance(m,dict):raise ValueError("month object")
        year=int(m["year"])
        if year not in (2023,2024):raise ValueError("outside historical year; rejected")
        try: mo=monthnum(m.get("month",m.get("name",m.get("month_name"))))
        except ValueError:raise ValueError("month field not recognized; keys="+",".join(sorted(m.keys())))
        ym=(year,mo)
        if ym not in expected or ym in seen:raise ValueError("month range mismatch/duplicate")
        seen.add(ym)
        entries=m.get("incidents")
        if not isinstance(entries,list):raise ValueError("missing explicit month incidents list")
        counts[f"{year}-{mo:02d}"]=len(entries);empty+=not entries
        for e in entries:
            if not isinstance(e,dict):raise ValueError("incident schema")
            code=e.get("code")
            if not isinstance(code,str) or not re.fullmatch(r"[a-z0-9]{12}",code):raise ValueError("incident ID schema")
            rows.append((ym,code))
    if seen!=expected:raise ValueError("incomplete quarter")
    if len({x[1] for x in rows})!=len(rows):raise ValueError("duplicate incident within quarter")
    return rows,counts,empty
def main():
    p=json.loads(P.read_text());results=[]
    for host in HOSTS:
        pages=[];allrows=[];counts={};stop=False
        for page,q in p["expected_pages"].items():
            item=dict(page=int(page),quarter=q,status="BLOCKED")
            if stop:item["error"]="prior mismatch/restriction; stopped"
            else:
                try:
                    raw=get(f"https://{host}/history.json?page={page}",4*1024*1024)
                    item["sha256"]=hashlib.sha256(raw).hexdigest()
                    rows,months,empty=parse(raw,q)
                    if set(counts)&set(months):raise ValueError("duplicate month across quarters")
                    if set(x[1] for x in rows)&set(x[1] for x in allrows):raise ValueError("duplicate incident across quarters")
                    allrows.extend(rows);counts.update(months)
                    item.update(status="QUARTER_PASS",declared_incidents=len(rows),monthly_counts=months,explicit_empty_months=empty)
                except Exception as e:
                    item["error"]=f"{type(e).__name__}: {e}"
                    # Stop on any unexpected response; do not page through current records.
                    stop=True
                time.sleep(1.1)
            pages.append(item)
        anchor=any(x[0]==(2024,2) and x[1]==ANCHOR[host] for x in allrows)
        results.append(dict(host=host,status="ENUMERATION_PASS" if len(counts)==24 and anchor else "BLOCKED",pages=pages,covered_months=len(counts),declared_incidents=len(allrows),anchor_found=anchor,monthly_counts=counts,incident_id_set_sha256=hashlib.sha256(json.dumps(sorted(allrows)).encode()).hexdigest()))
    report=dict(scope="2023-24 declared incident enumeration only; no prices",protocol_sha256=hashlib.sha256(P.read_bytes()).hexdigest(),results=results,
        enumeration_gate=all(x["status"]=="ENUMERATION_PASS" for x in results),modeling_gate=False,
        limitations=["retrospective provider listing; omitted/deleted incidents unknown","month record is not first-publication proof; no incident content fetched","page mapping can shift; rejects mismatched quarters","no raw records persisted; no holdout"])
    pathlib.Path("r12b_population.json").write_text(json.dumps(report,indent=2)+"\n");print(json.dumps(report,indent=2))
    return 0 if report["enumeration_gate"] else 1
if __name__=="__main__":raise SystemExit(main())
