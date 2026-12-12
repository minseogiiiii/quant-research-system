"""R12 historical source feasibility, never fetch prices or contemporary feeds."""
import datetime as dt
import hashlib,html,json,math,pathlib,re,time,urllib.request,urllib.error
from collections import Counter
from zoneinfo import ZoneInfo
HERE=pathlib.Path(__file__).resolve().parent
PROTOCOL=HERE/"r12_source_protocol.json"
SEC="https://www.sec.gov/Archives/"
UA="QuantResearchSystem historical research https://github.com/minseogiiiii/quant-research-system"
CIKS={"1050446":"MSTR","1507605":"MARA","1167419":"RIOT"}
PERIODS=((2023,1),(2024,3))
CAP=80*1024*1024

def get(url,cap=CAP):
    req=urllib.request.Request(url,headers={"User-Agent":UA,"Accept-Encoding":"identity"})
    with urllib.request.urlopen(req,timeout=35) as resp:
        raw=resp.read(cap+1)
    if len(raw)>cap: raise ValueError("byte cap")
    return raw

def digest(raw): return hashlib.sha256(raw).hexdigest()

def index(raw,year,q):
    rows=[]; amends=Counter(); seen=set()
    for line in raw.decode("latin-1").splitlines():
        p=line.split("|")
        if len(p)!=5 or p[0] not in CIKS or p[2] not in ("8-K","8-K/A"): continue
        cik,name,form,date,path=p
        d=dt.date.fromisoformat(date)
        if d.year!=year or (d.month-1)//3+1!=q: raise ValueError("index date scope")
        if not re.fullmatch(r"edgar/data/"+cik+r"/\d{10}-"+str(year)[2:]+r"-\d{6}\.txt",path): raise ValueError("index path scope")
        if path in seen: raise ValueError("duplicate filing")
        seen.add(path)
        if form=="8-K/A": amends[CIKS[cik]]+=1; continue
        rows.append((date,path,cik))
    if not rows: raise ValueError("no target 8-K rows")
    return sorted(rows),dict(amends)

def header(raw,path,date,cik):
    s=raw.decode("latin-1")
    h=s.split("</SEC-HEADER>",1)[0]
    match=re.search(r"<ACCEPTANCE-DATETIME>(\d{14})",h)
    if not match: raise ValueError("acceptance missing")
    if not re.search(r"ACCESSION NUMBER:\s*"+re.escape(path.rsplit("/",1)[-1][:-4])+r"\b",h): raise ValueError("accession mismatch")
    if not re.search(r"CENTRAL INDEX KEY:\s*0*"+cik+r"\b",h): raise ValueError("CIK mismatch")
    if not re.search(r"CONFORMED SUBMISSION TYPE:\s*8-K\s*$",h,re.M): raise ValueError("form mismatch")
    if not re.search(r"FILED AS OF DATE:\s*"+date.replace("-","")+r"\b",h): raise ValueError("file date mismatch")
    t=dt.datetime.strptime(match.group(1),"%Y%m%d%H%M%S")
    if not 2023<=t.year<=2024 or abs((dt.date.fromisoformat(date)-t.date()).days)>5: raise ValueError("acceptance scope")
    docs=re.findall(r"<DOCUMENT>(.*?)</DOCUMENT>",s,re.S|re.I)
    main=[d for d in docs if re.search(r"(?mi)^<TYPE>8-K\s*$",d)]
    if len(main)!=1: raise ValueError("primary document count")
    body=html.unescape(re.sub(r"<[^>]*>"," ",main[0]))
    body=re.sub(r"\s+"," ",body).lower()
    if len(body)<300: raise ValueError("body incomplete")
    return dict(acceptance_utc=t.replace(tzinfo=ZoneInfo("America/New_York")).astimezone(dt.timezone.utc).isoformat(),
                after_1730_et=t.time()>=dt.time(17,30),filing_date_differs=t.date()!=dt.date.fromisoformat(date),
                btc_keyword=bool(re.search(r"\bbitcoin\b|\bbtc\b",body)),
                acquisition_keyword=bool(re.search(r"\bacquir(?:ed|es|ing)\b|\bpurchas(?:ed|es|ing)\b",body)),
                forward_keyword=bool(re.search(r"\bintend(?:s|ed)? to\b|\bplans? to\b|\bwill use\b",body)),
                holdings_keyword=bool(re.search(r"\bholdings\b|\bheld an aggregate\b",body)))

def audit_sec():
    result=[]; stop=False
    for y,q in PERIODS:
        item=dict(period=f"{y}Q{q}",status="BLOCKED",samples=[])
        if stop:
            item["error"]="SEC access restriction; stopped without retry"
            result.append(item);continue
        try:
            raw=get(f"{SEC}edgar/full-index/{y}/QTR{q}/master.idx")
            rows,amends=index(raw,y,q)
            item.update(index_sha256=digest(raw),counts=dict(Counter(CIKS[x[2]] for x in rows)),amendment_counts=amends)
            for cik in CIKS:
                subset=[x for x in rows if x[2]==cik][:2]
                if len(subset)<2: raise ValueError("insufficient fixed issuer sample")
                for date,path,_ in subset:
                    time.sleep(1.1)
                    data=get(SEC+path,16*1024*1024)
                    meta=header(data,path,date,cik)
                    item["samples"].append(dict(issuer=CIKS[cik],filing_sha256=digest(data),**meta))
            item["status"]="HEADER_BODY_PASS"
        except Exception as e:
            item["error"]=f"{type(e).__name__}: {e}"
            if isinstance(e,urllib.error.HTTPError) and e.code in (403,429): stop=True
        result.append(item)
        time.sleep(1.1)
    return result

def parse_iso(x):
    v=dt.datetime.fromisoformat(x.replace("Z","+00:00"))
    if v.tzinfo is None: raise ValueError("timezone missing")
    return v.astimezone(dt.timezone.utc)
def minute(v): return v.replace(second=0,microsecond=0)

def incident(anchor,raw):
    obj=json.loads(raw)
    if "incident" in obj: obj=obj["incident"]
    if obj["id"]!=anchor["id"]: raise ValueError("incident identity")
    updates=obj["incident_updates"]
    if not isinstance(updates,list) or len(updates)<2: raise ValueError("missing updates")
    rows=[]; ids=set()
    for u in updates:
        if u["id"] in ids or u.get("incident_id")!=anchor["id"]: raise ValueError("duplicate or unrelated update")
        ids.add(u["id"])
        shown=parse_iso(u["display_at"]);created=parse_iso(u["created_at"]);updated=parse_iso(u["updated_at"])
        if shown.year not in (2023,2024) or created.year not in (2023,2024): raise ValueError("outside historical scope")
        if updated<created: raise ValueError("update time reversal")
        rows.append((shown,created,updated,u["status"]))
    rows.sort()
    first,last=rows[0],rows[-1]
    if minute(first[0])!=parse_iso(anchor["first_posted_utc"]) or minute(last[0])!=parse_iso(anchor["resolved_posted_utc"]): raise ValueError("official HTML anchor mismatch")
    if first[3]!="investigating" or last[3]!="resolved": raise ValueError("unexpected status endpoints")
    return dict(update_count=len(rows),first_display_utc=first[0].isoformat(),first_created_utc=first[1].isoformat(),
      last_display_utc=last[0].isoformat(),display_created_differ_count=sum(x[0]!=x[1] for x in rows),
      edited_after_creation_count=sum(x[2]>x[1] for x in rows),
      max_abs_display_creation_seconds=max(abs((x[0]-x[1]).total_seconds()) for x in rows),
      elapsed_minutes=(last[0]-first[0]).total_seconds()/60,
      onset_to_first_post_minutes=(first[0]-parse_iso(anchor["onset_utc"])).total_seconds()/60 if anchor["onset_utc"] else None)

def audit_incidents(p):
    result=[]
    for a in p["r12b"]["anchors"]:
        item=dict(host=a["host"],id=a["id"],status="BLOCKED")
        try:
            url=f"https://{a['host']}/api/v2/incidents/{a['id']}.json"
            raw=get(url,2*1024*1024)
            item.update(sha256=digest(raw),**incident(a,raw),status="ANCHOR_PASS")
        except Exception as e:
            item["error"]=f"{type(e).__name__}: {e}"
        result.append(item)
    return result

def selftest():
    assert parse_iso("2024-02-28T09:40:00-08:00")==parse_iso("2024-02-28T17:40:00Z")
    rows,_=index(b"1050446|M|8-K|2023-01-03|edgar/data/1050446/0001193125-23-000001.txt\n",2023,1)
    assert len(rows)==1
    try: index(b"1050446|M|8-K|2025-01-03|edgar/data/1050446/0001193125-25-000001.txt\n",2023,1)
    except ValueError: pass
    else: raise AssertionError("scope guard")
    a=dict(id="a",first_posted_utc="2024-02-06T10:22:00+00:00",resolved_posted_utc="2024-02-06T15:09:00+00:00",onset_utc=None)
    u=lambda i,t,s:dict(id=i,incident_id="a",display_at=t,created_at=t,updated_at=t,status=s)
    obj=dict(id="a",incident_updates=[u("2","2024-02-06T15:09:00Z","resolved"),u("1","2024-02-06T10:22:00Z","investigating")])
    assert incident(a,json.dumps(obj).encode())["elapsed_minutes"]==287

def main():
    selftest(); p=json.loads(PROTOCOL.read_text())
    sec=audit_sec(); status=audit_incidents(p)
    report=dict(scope="historical source-only; no prices or returns",protocol_sha256=digest(PROTOCOL.read_bytes()),selftest="PASS",sec=sec,incidents=status,
      sec_header_gate=all(x["status"]=="HEADER_BODY_PASS" for x in sec),
      incident_anchor_gate=all(x["status"]=="ANCHOR_PASS" for x in status),
      modeling_gate=False,limitations=["SEC acceptance is not first public dissemination; keyword matches are not event labels","two incident anchors not complete population; display time may be edited; no verified market receipt","no prices, no execution or independent raw replay"],alpha_status="NO_CONFIRMED_EXECUTABLE_ALPHA")
    pathlib.Path("r12_source.json").write_text(json.dumps(report,indent=2)+"\n");print(json.dumps(report,indent=2))
    return 0 if report["sec_header_gate"] and report["incident_anchor_gate"] else 1
if __name__=="__main__": raise SystemExit(main())
