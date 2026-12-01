"""Instrument an exact synthetic-only checkout; never publish changed collector."""
from pathlib import Path


def replace_once(source, before, after, label="fixture"):
    count = source.count(before)
    if count != 1:
        raise ValueError(f"Q299D2_ANCHOR_MISMATCH_{label}_{count}")
    return source.replace(before, after, 1)


def collector(source):
    replacements = [
        ("const m=JSON.parse(raw),seq=m.sequence_num;",
         "const m=JSON.parse(raw),seq=m.sequence_num;"
         "\n  if(syntheticFixture)globalThis.__q299d2Trace?.(seq,'receive',mono);"
         "\n  if(syntheticFixture)globalThis.__q299d2Trace?.(seq,'parsed');"),
        ("append(raw,seq,received,mono);c.snapshots=",
         "if(syntheticFixture)globalThis.__q299d2Trace?.(seq,'validated');"
         "\n  append(raw,seq,received,mono);"
         "if(syntheticFixture)globalThis.__q299d2Trace?.(seq,'append_return');c.snapshots="),
        ("diskAdmission(bytes.length);",
         "if(syntheticFixture)globalThis.__q299d2Trace?.(seq,'envelope');"
         "\n  diskAdmission(bytes.length);"),
        ("const started=process.hrtime.bigint();\n if(fs.writeSync(fd,bytes)",
         "const started=process.hrtime.bigint();"
         "\n  if(syntheticFixture)globalThis.__q299d2Trace?."
         "(seq,'write_start',started.toString());"
         "\n  if(fs.writeSync(fd,bytes)"),
        ("const elapsed=Number(process.hrtime.bigint()-started);",
         "const ended=process.hrtime.bigint();"
         "\n  const elapsed=Number(ended-started);"
         "\n  if(syntheticFixture)globalThis.__q299d2Trace?."
         "(seq,'write_end',ended.toString());"),
    ]
    for index, (before, after) in enumerate(replacements):
        source = replace_once(source, before, after, f"collector_{index}")
    return source


def fixture(source):
    patched = replace_once(
        source,
        """   for(const events of [variant[0],variant[1],variant[0]]){
    const text=wireText(events,this.seq++);
    raw.push(text);
    this.fire('message',{data:text});
   }""",
        """   const phaseTrace=[];
   for(const events of [variant[0],variant[1],variant[0]]){
    const text=wireText(events,this.seq++);
    raw.push(text);
    const seq=this.seq-1;
    const trace={sequence:seq};
    globalThis.__q299d2Trace=(s,key,stamp)=>{
     if(s===seq){
      if(Object.hasOwn(trace,key))throw Error('Q299D2_DUPLICATE_PHASE');
      trace[key]=stamp??process.hrtime.bigint().toString();
     }
    };
    try{
     trace.offer=process.hrtime.bigint().toString();
     this.fire('message',{data:text});
     trace.callback_return=process.hrtime.bigint().toString();
    }finally{delete globalThis.__q299d2Trace;}
    phaseTrace.push(trace);
   }""",
    )
    return replace_once(
        patched,
        "frame_bytes:sizes,prebuilt:true,",
        "frame_bytes:sizes,prebuilt:true,phase_trace:phaseTrace,",
    )


def main():
    root = Path("btc_eth_terminal")
    c = root / "scripts/btc_eth_multiday_v20.mjs"
    f = root / "tests/q292_dual_source_mock.mjs"
    # Validate both inputs before mutating either temporary file.
    collector_text = collector(c.read_text())
    fixture_text = fixture(f.read_text())
    c.write_text(collector_text)
    f.write_text(fixture_text)
    print("Q299D2_EXACT_ANCHORS_PASS")


if __name__ == "__main__":
    main()
