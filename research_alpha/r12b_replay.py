"""Exact historical Wayback content replay; no contemporary requests or prices."""
import datetime as dt,hashlib,html,json,pathlib,re,urllib.request,urllib.parse,urllib.error,time
from html.parser import HTMLParser
from r12_source import UA
TARGETS=[
 ("solana_incident","20240206120122","https://status.solana.com/incidents/n5kcgs8dl9pj",["investigating","engineers from across the ecosystem","10:22"]),
 ("coinbase_incident","20240228175643","https://status.coinbase.com/incidents/qlpwww1zsm2y",["investigating","zero balance","09:40"]),
 ("solana_history","20240228081610","https://status.solana.com/history",[]),
 ("coinbase_history_first","20240228180103","https://status.coinbase.com/history",[]),
 ("coinbase_history_last","20240304021124","https://status.coinbase.com/history",[])]
CAP=8*1024*1024
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        raise ValueError("redirect not followed: exact capture required")
class Extract(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.skip=0;self.text=[];self.links=set()
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","noscript"): self.skip+=1
        if tag=="a":
            href=dict(attrs).get("href","")
            m=re.search(r"/incidents/([a-z0-9]{12})(?:[/?#]|$)",href)
            if m:self.links.add(m[1])
    def handle_endtag(self,tag):
        if tag in ("script","style","noscript") and self.skip:self.skip-=1
    def handle_data(self,data):
        if not self.skip:self.text.append(data)
def validate(name,stamp,url,expected,raw,memento):
    if memento:
        from email.utils import parsedate_to_datetime
        t=parsedate_to_datetime(memento).astimezone(dt.timezone.utc).strftime("%Y%m%d%H%M%S")
        if t!=stamp: raise ValueError("capture header timestamp mismatch")
    p=Extract();p.feed(raw.decode("utf-8",errors="replace"))
    txt=re.sub(r"\s+"," "," ".join(p.text)).lower()
    if len(txt)<100:raise ValueError("short replay content")
    if expected:
        checks=[x in txt for x in expected]
        return dict(status="CONTENT_ANCHOR_PASS" if all(checks) else "ANCHOR_NOT_RECONCILED",
          anchor_checks=checks,visible_text_chars=len(txt),memento_datetime_present=bool(memento))
    return dict(status="HISTORY_CONTENT_READ",incident_link_count=len(p.links),visible_text_chars=len(txt),
                known_anchor_present=any(x in p.links for x in ("n5kcgs8dl9pj","qlpwww1zsm2y")),
                memento_datetime_present=bool(memento))
def main():
    items=[];stop=False
    opener=urllib.request.build_opener(NoRedirect)
    for name,stamp,url,expected in TARGETS:
        item=dict(name=name,capture_utc=stamp,original=url,status="BLOCKED")
        if stop:item["error"]="access limit; no retries"
        else:
            try:
                if not stamp.startswith("2024"):raise ValueError("capture scope")
                replay=f"https://web.archive.org/web/{stamp}id_/{url}"
                req=urllib.request.Request(replay,headers={"User-Agent":UA,"Accept-Encoding":"identity"})
                with opener.open(req,timeout=25) as response:
                    if response.geturl()!=replay:raise ValueError("unexpected final URL")
                    raw=response.read(CAP+1);memento=response.headers.get("Memento-Datetime")
                if len(raw)>CAP:raise ValueError("byte cap")
                item.update(sha256=hashlib.sha256(raw).hexdigest(),**validate(name,stamp,url,expected,raw,memento))
            except Exception as exc:
                item["error"]=f"{type(exc).__name__}: {exc}"
                if isinstance(exc,urllib.error.HTTPError) and exc.code in (403,429):stop=True
        items.append(item);time.sleep(1.1)
    report=dict(scope="five fixed 2024 archive content captures, no outcomes or raw redistribution",results=items,modeling_gate=False,
        limitations=["visible text anchor reconciliation is not cryptographic proof of original disclosure or earliest receipt","history link count is not complete event population; no link following","capture metadata may not prove replay content if Memento header absent"])
    pathlib.Path("r12b_replay.json").write_text(json.dumps(report,indent=2)+"\n");print(json.dumps(report,indent=2))
    return 0 if all(x["status"] in ("CONTENT_ANCHOR_PASS","HISTORY_CONTENT_READ") for x in items) else 1
if __name__=="__main__":raise SystemExit(main())
