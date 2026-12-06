"""Metadata/coverage only for two development dates, no strategy or live activity."""
import csv
import datetime as dt
import hashlib
import io
import json
import math
import sys
import urllib.error
import zipfile
from pathlib import Path
from urllib.request import Request,urlopen

ROOT="https://data.binance.vision/data/futures/um/"
DAYS=("2022-06-15","2022-09-13")
SYMBOLS=("BTCUSDT","ETHUSDT")
def get(url,limit):
    with urlopen(Request(url,headers={"User-Agent":"R4-research/1.0"}),timeout=30) as response:
        if response.status!=200 or response.geturl()!=url:raise ValueError("HTTP_REDIRECT")
        raw=response.read(limit+1)
    if len(raw)>limit:raise ValueError("SIZE")
    return raw
def audit(symbol,day,kind):
    suffix=day[:7] if kind=="fundingRate" else day
    period="monthly" if kind=="fundingRate" else "daily"
    name=f"{symbol}-{kind}-{suffix}.zip"
    url=ROOT+f"{period}/{kind}/{symbol}/{name}"
    raw=get(url,2_000_000)
    checksum=get(url+".CHECKSUM",2000).decode().split()
    actual=hashlib.sha256(raw).hexdigest()
    if len(checksum)!=2 or checksum[0].lower()!=actual or checksum[1].lstrip("*")!=name:raise ValueError("CHECKSUM")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members=z.infolist()
        if len(members)!=1 or members[0].is_dir() or members[0].file_size>3_000_000:raise ValueError("ZIP_LAYOUT")
        text=z.read(members[0]).decode("utf-8-sig")
    reader=csv.DictReader(io.StringIO(text))
    rows=list(reader); fields=reader.fieldnames
    if not rows or len(rows)>1000 or not fields or any(None in row for row in rows):raise ValueError("CSV")
    if kind=="fundingRate":
        required={"calc_time","funding_interval_hours","last_funding_rate"}
        if not required<=set(fields):raise ValueError("FUNDING_SCHEMA")
        timestamps=[dt.datetime.fromtimestamp(int(x["calc_time"])/1000,dt.UTC) for x in rows]
        for x in rows:
            if not math.isfinite(float(x["last_funding_rate"])) or not 0<float(x["funding_interval_hours"])<=24:raise ValueError("FUNDING_VALUE")
        date_ok=all(t.strftime("%Y-%m")==day[:7] for t in timestamps)
    else:
        required={"create_time","symbol","sum_open_interest","sum_open_interest_value"}
        if not required<=set(fields):raise ValueError("OI_SCHEMA")
        timestamps=[dt.datetime.fromisoformat(x["create_time"]).replace(tzinfo=dt.UTC) for x in rows]
        if any(x["symbol"]!=symbol or not math.isfinite(float(x["sum_open_interest"])) or not math.isfinite(float(x["sum_open_interest_value"])) or float(x["sum_open_interest"])<=0 or float(x["sum_open_interest_value"])<=0 for x in rows):raise ValueError("OI_VALUE")
        date_ok=all(t.date().isoformat()==day for t in timestamps)
    if not date_ok or len(set(timestamps))!=len(timestamps) or timestamps!=sorted(timestamps):raise ValueError("TIME_SCHEMA")
    gaps=sorted(set(int((b-a).total_seconds()) for a,b in zip(timestamps,timestamps[1:])))
    return {"symbol":symbol,"kind":kind,"development_date":day,"url":url,"sha256":actual,"official_checksum_verified":True,"rows":len(rows),"header":fields,"first_timestamp_utc":timestamps[0].isoformat(),"last_timestamp_utc":timestamps[-1].isoformat(),"observed_intervals_seconds":gaps,"publication_time":"UNATTESTED","status":"SCHEMA_AND_INTEGRITY_ONLY"}
def main():
    if len(sys.argv)!=2:raise ValueError("output")
    rows=[]
    for s in SYMBOLS:
        for d in DAYS:
            for k in ("fundingRate","metrics"):
                try: rows.append(audit(s,d,k))
                except (ValueError,OSError,UnicodeError,zipfile.BadZipFile,KeyError) as exc:
                    rows.append({"symbol":s,"kind":k,"development_date":d,"status":"REJECTED","reason":str(exc)[:250]})
    result={"scope":"DEVELOPMENT_SAMPLE_METADATA_ONLY","source":ROOT,"samples":rows,"qualified_for_research":False,"limitations":["cross-venue Binance USDT perpetual vs Coinbase USD spot","observational timestamp convention and historical feature availability not attested","no market outcome evaluated"],"execution_authorized":False}
    out=Path(sys.argv[1]);out.write_text(json.dumps(result,indent=2,allow_nan=False))
    print("R4_PREFLIGHT="+json.dumps(result,separators=(",",":"),allow_nan=False),flush=True)
if __name__=="__main__":main()
