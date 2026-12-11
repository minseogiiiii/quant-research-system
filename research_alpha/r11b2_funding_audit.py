"""Check 2024 BTCUSDT realized funding timestamps against assumed schedule."""
import csv,calendar,datetime as dt,hashlib,io,json,math,pathlib,zipfile
from preflight import BASE,fetch
rows=[]
for month in range(1,13):
    ym=f"2024-{month:02d}"
    u=f"{BASE}/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{ym}.zip"
    item=dict(month=ym,status="BLOCKED")
    try:
        raw=fetch(u,1024*1024); h=hashlib.sha256(raw).hexdigest()
        if fetch(u+".CHECKSUM",4096).decode().split()[0].lower()!=h: raise ValueError("checksum")
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            files=[n for n in z.infolist() if n.filename.endswith(".csv")]
            if len(files)!=1 or files[0].file_size>1024*1024: raise ValueError("archive")
            data=list(csv.DictReader(io.StringIO(z.read(files[0]).decode("utf-8-sig"))))
        times=[]; offsets=[]
        for row in data:
            t=int(row["calc_time"]); expected=round(t/28_800_000)*28_800_000
            if not math.isfinite(float(row["last_funding_rate"])): raise ValueError("invalid rate")
            if float(row["funding_interval_hours"])!=8: raise ValueError("non-eight-hour interval")
            times.append(expected); offsets.append(abs(t-expected))
        start=int(dt.datetime(2024,month,1,tzinfo=dt.timezone.utc).timestamp()*1000)
        end=start+calendar.monthrange(2024,month)[1]*86400000
        if sorted(times)!=list(range(start,end,28_800_000)) or max(offsets,default=999999)>1000: raise ValueError("schedule/grid mismatch")
        item.update(status="PASS",sha256=h,rows=len(times),max_offset_ms=max(offsets))
    except Exception as e: item["error"]=f"{type(e).__name__}: {e}"
    rows.append(item)
report=dict(scope="2024 retrospective funding calendar only; no signal or returns",results=rows,all_pass=all(x["status"]=="PASS" for x in rows))
pathlib.Path("r11b2_funding_audit.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
raise SystemExit(0 if report["all_pass"] else 1)
