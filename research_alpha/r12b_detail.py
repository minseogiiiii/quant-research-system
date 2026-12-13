"""Deterministic historical incident detail audit; not a price study."""
import hashlib,json,pathlib,re,time,urllib.error
from collections import Counter,defaultdict
from r12b_population import parse,HOSTS,ANCHOR
from r12_source import get,parse_iso
HERE=pathlib.Path(__file__).resolve().parent
P=HERE/"r12b_detail_protocol.json"
POP=HERE/"evidence/r12b_population_20261213.json"
MAP=HERE/"r12b_population_protocol.json"
def h(raw):return hashlib.sha256(raw).hexdigest()
PATTERNS={
 "trading_access":r"\b(?:unable|inability|unavailable|issues?|errors?|delays?|fail(?:ed|ure|ing)?|disable[ds]?|halt(?:ed)?|degraded|not able|cannot|can't|may not)\b.{0,100}\b(?:trad(?:e|es|ing)|orders?|buy(?:ing)?|sell(?:ing)?|convert(?:ing)?|execution)\b|\b(?:trad(?:e|es|ing)|orders?|buy(?:ing)?|sell(?:ing)?|execution)\b.{0,100}\b(?:unavailable|issues?|errors?|delays?|fail(?:ed|ure|ing)?|disabled?|halted?|degraded)\b",
 "transfer":r"\b(?:deposits?|withdrawals?|send(?:s|ing)?|receiv(?:e|es|ing)|transfers?)\b",
 "account":r"\b(?:log[ -]?in|sign[ -]?in|account access)\b",
 "maintenance":r"\bscheduled maintenance\b",
 "network":r"\b(?:block production|finality|cluster|network outage)\b"}
def inspect(raw,ident,ym):
    o=json.loads(raw);o=o.get("incident",o)
    if o["id"]!=ident:raise ValueError("detail identity mismatch")
    updates=o["incident_updates"]
    if not isinstance(updates,list) or not updates:raise ValueError("empty updates")
    ids=set(); times=[]
    for u in updates:
        if u["id"] in ids or u["incident_id"]!=ident:raise ValueError("update identity")
        ids.add(u["id"])
        created=parse_iso(u["created_at"])
        displayed=parse_iso(u["display_at"])
        edited=parse_iso(u["updated_at"])
        if created.year not in (2023,2024) or displayed.year not in (2023,2024):raise ValueError("update outside scope")
        if edited<created:raise ValueError("edit time reversed")
        times.append((created,displayed,edited,u))
    times.sort(key=lambda x:x[0])
    t,d,e,u=times[0]
    if len(times)>1 and times[1][0]==t:raise ValueError("ambiguous earliest creation")
    strict=(t.year,t.month)==ym and t==d==e
    body=u.get("body")
    if not isinstance(body,str) or not body.strip():raise ValueError("empty first body")
    body=re.sub(r"\s+"," ",body.lower())
    flags=[name for name,pat in PATTERNS.items() if re.search(pat,body)]
    return dict(status="PASS",strict_first_metadata=strict,month_match=(t.year,t.month)==ym,
       display_equals_created=t==d,first_edited=e>t,first_status=u.get("status","unknown"),
       update_count=len(times),first_body_sha256=h(body.encode()),flags=flags if strict else [],
       other=not flags if strict else None)
def choose(rows,host):
    if host==HOSTS[0]:return sorted(rows)
    groups=defaultdict(list)
    for ym,ident in rows:groups[ym].append(ident)
    return [(ym,min(ids,key=lambda v:h(("R12B-DETAIL-01|"+v).encode()))) for ym,ids in sorted(groups.items())]
def main():
    pop=json.loads(POP.read_text())["report"]
    if not pop["enumeration_gate"]:raise ValueError("population gate required")
    expected={x["host"]:x for x in pop["results"]}
    pages=json.loads(MAP.read_text())["expected_pages"]
    results=[]
    for host in HOSTS:
        item=dict(host=host,status="BLOCKED",sample=[])
        try:
            rows=[]
            for page,q in pages.items():
                raw=get(f"https://{host}/history.json?page={page}",4*1024*1024)
                part,_,_=parse(raw,q);rows.extend(part);time.sleep(1.1)
            if h(json.dumps(sorted(rows)).encode())!=expected[host]["incident_id_set_sha256"]:raise ValueError("population ID digest changed")
            chosen=choose(rows,host)
            if len(chosen)!=(3 if host==HOSTS[0] else 24):raise ValueError("sample size changed")
            extra=[r for r in rows if r[1]==ANCHOR[host] and r not in chosen]
            stop=False
            for ym,ident in chosen+extra:
                record=dict(month=f"{ym[0]}-{ym[1]:02d}",id_hash=h(ident.encode()),sampling_role="sample" if (ym,ident) in chosen else "anchor_only",status="BLOCKED")
                if stop:record["error"]="prior restriction; stopped"
                else:
                    try:
                        raw=get(f"https://{host}/api/v2/incidents/{ident}.json",2*1024*1024)
                        record.update(response_sha256=h(raw),**inspect(raw,ident,ym))
                    except Exception as exc:
                        record["error"]=f"{type(exc).__name__}: {exc}"
                        if isinstance(exc,urllib.error.HTTPError) and exc.code in (403,429):stop=True
                    time.sleep(1.1)
                item["sample"].append(record)
            primary=[r for r in item["sample"] if r["sampling_role"]=="sample"]
            strict=[r for r in primary if r.get("strict_first_metadata")]
            item.update(status="SAMPLE_COMPLETE" if all(r["status"]=="PASS" for r in item["sample"]) else "PARTIAL",
                        selected=len(primary),detail_pass=sum(r["status"]=="PASS" for r in primary),
                        strict_first_metadata=len(strict),flag_counts=dict(Counter(x for r in strict for x in r["flags"])),
                        other_count=sum(r["other"] for r in strict),first_status_counts=dict(Counter(r["first_status"] for r in strict)),
                        edited_first_count=sum(r.get("first_edited",False) for r in primary),
                        display_creation_mismatch=sum(r.get("status")=="PASS" and not r["display_equals_created"] for r in primary))
        except Exception as exc:item["error"]=f"{type(exc).__name__}: {exc}"
        results.append(item)
    report=dict(scope="historical detail sample, no market outcomes",protocol_sha256=h(P.read_bytes()),results=results,modeling_gate=False,
        limitations=["month-stratified sample not equal event-probability; do not extrapolate raw fraction","regex flags overlap and are not semantic labels","present-day metadata not immutable first-publication or independent receipt","no prices, execution or raw text persisted"])
    pathlib.Path("r12b_detail.json").write_text(json.dumps(report,indent=2)+"\n");print(json.dumps(report,indent=2))
    return 0 if all(x["status"]=="SAMPLE_COMPLETE" for x in results) else 1
if __name__=="__main__":raise SystemExit(main())
