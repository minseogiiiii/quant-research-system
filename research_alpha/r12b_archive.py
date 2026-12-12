"""R12B bounded historical archive availability, not a market outcome test."""
import datetime as dt,hashlib,json,pathlib,urllib.parse,urllib.error,time
from r12_source import get,parse_iso
CDX="https://web.archive.org/cdx/search/cdx"
TARGETS=(
 ("solana_incident","https://status.solana.com/incidents/n5kcgs8dl9pj","20240206","20240208","2024-02-06T10:22:42.114Z"),
 ("coinbase_incident","https://status.coinbase.com/incidents/qlpwww1zsm2y","20240228","20240301","2024-02-28T17:40:25.863Z"),
 ("solana_history","https://status.solana.com/history","20240201","20240307",None),
 ("coinbase_history","https://status.coinbase.com/history","20240201","20240307",None))
def parse(raw,target):
    name,url,start,end,posted=target
    rows=json.loads(raw)
    if rows==[]: return dict(captures=0,status="NO_INDEXED_CAPTURE")
    if not isinstance(rows,list) or rows[0]!=["timestamp","original","statuscode","digest"]: raise ValueError("CDX schema")
    if len(rows)>=501: raise ValueError("capture cap or truncation")
    expected=urllib.parse.urlsplit(url)
    stamps=[]
    for t,original,status,h in rows[1:]:
        if len(t)!=14 or not t.isdigit() or not start<=t[:8]<=end or status!="200" or not h: raise ValueError("capture scope or status")
        actual=urllib.parse.urlsplit(original)
        if actual.hostname!=expected.hostname or actual.path.rstrip("/")!=expected.path.rstrip("/") or actual.query: raise ValueError("capture URL scope")
        stamps.append(dt.datetime.strptime(t,"%Y%m%d%H%M%S").replace(tzinfo=dt.timezone.utc))
    if not stamps: return dict(captures=0,status="NO_INDEXED_CAPTURE")
    first=min(stamps)
    return dict(captures=len(stamps),unique_timestamps=len(set(stamps)),first_capture_utc=first.isoformat(),last_capture_utc=max(stamps).isoformat(),
       first_capture_minus_display_minutes=(first-parse_iso(posted)).total_seconds()/60 if posted else None,
       status="INDEXED_CAPTURE_FOUND")
def main():
    result=[]; stop=False
    for target in TARGETS:
        name,url,start,end,posted=target
        item=dict(name=name,url=url,start=start,end=end,status="BLOCKED")
        if stop:
            item["error"]="prior access restriction; no retry"
        else:
            try:
                args={"url":url,"from":start,"to":end,"matchType":"exact","output":"json","fl":"timestamp,original,statuscode,digest","filter":"statuscode:200","limit":500}
                raw=get(CDX+"?"+urllib.parse.urlencode(args),2*1024*1024)
                item.update(sha256=hashlib.sha256(raw).hexdigest(),**parse(raw,target))
            except Exception as e:
                item["error"]=f"{type(e).__name__}: {e}"
                if isinstance(e,urllib.error.HTTPError) and e.code in (403,429): stop=True
        result.append(item);time.sleep(1.1)
    report=dict(scope="2024 February historical archive metadata only; no price outcomes or 2025+ data",
      results=result,modeling_gate=False,limitations=["capture index is not proof of content or first market availability; no content replay","absence of indexed capture is not absence of incident","history snapshots cannot by themselves prove full population"])
    pathlib.Path("r12b_archive.json").write_text(json.dumps(report,indent=2)+"\n");print(json.dumps(report,indent=2))
    return 0 if all(x["status"]!="BLOCKED" for x in result) else 1
if __name__=="__main__": raise SystemExit(main())
