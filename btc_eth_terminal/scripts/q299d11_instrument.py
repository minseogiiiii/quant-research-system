"""Instrument disposable synthetic D10 checkout; retain unchanged Q299 gates."""
from pathlib import Path


def replace(source, before, after, label):
    if source.count(before) != 1:
        raise ValueError("D11_ANCHOR_" + label)
    return source.replace(before, after, 1)


def collector(source):
    pairs = [
        ("const m=JSON.parse(raw),seq=m.sequence_num;",
         "const m=JSON.parse(raw),seq=m.sequence_num;"
         "\n globalThis.__d11?.(seq,'receive',mono);"
         "\n globalThis.__d11?.(seq,'parsed');"),
        ("append(raw,seq,received,mono,next);",
         "globalThis.__d11?.(seq,'validated');"
         "\n append(raw,seq,received,mono,next);"),
        ("const index=ordinal;",
         "globalThis.__d11?.(seq,'envelope');\n const index=ordinal;"),
        ("ordinal++;acceptedRaw+=rawBytes.length;acceptedBytes+=bytes.length;",
         "ordinal++;acceptedRaw+=rawBytes.length;acceptedBytes+=bytes.length;"
         "\n globalThis.__d11?.(seq,'submitted');"),
    ]
    for i, (before, after) in enumerate(pairs):
        source = replace(source, before, after, str(i))
    return source


def fixture(source):
    before = """   for(const events of [variant[0],variant[1],variant[0]]){
    const text=wireText(events,this.seq++);
    raw.push(text);
    this.fire('message',{data:text});
   }"""
    after = """   const trace=[];
   for(const events of [variant[0],variant[1],variant[0]]){
    const text=wireText(events,this.seq++);
    raw.push(text);
    const sequence=this.seq-1, wall={}, cpu={};
    const mark=(key,stamp)=>{
     if(Object.hasOwn(wall,key))throw Error('D11_DUPLICATE_PHASE');
     wall[key]=stamp??process.hrtime.bigint().toString();
     if(key!=='receive'){
      const c=process.threadCpuUsage();cpu[key]=c.user+c.system;
     }
    };
    globalThis.__d11=(s,key,stamp)=>{if(s===sequence)mark(key,stamp);};
    try{
     mark('offer');this.fire('message',{data:text});mark('returned');
    }finally{delete globalThis.__d11;}
    trace.push({sequence,wall,cpu});
   }"""
    source = replace(source, before, after, "fixture")
    return replace(source, "frame_bytes:sizes,prebuilt:true,",
                   "frame_bytes:sizes,prebuilt:true,d11_trace:trace,", "receipt")


def harness(source):
    source = replace(source, "CYCLES = 6",
                     "from q299d11_receiver_attribution import attribute\n\nCYCLES = 6",
                     "import")
    source = replace(source, '"large_sequences": [], "records": 0}',
                     '"large_sequences": [], "records": 0, "d11_records": {}}',
                     "metrics")
    source = replace(source, 'm["large_sequences"].append(seq)',
                     'm["large_sequences"].append(seq)\n'
                     '                    m["d11_records"][seq] = (\n'
                     '                        int(env["local_monotonic_ns"]),'
                     ' len(line))',
                     "archive")
    source = replace(source, '"passed": all(checks.values())}',
                     '"d11": attribute(attempts[i][0], m["d11_records"]),\n'
                     '                       "passed": all(checks.values())}', "join")
    return replace(source, '"schema": "q299d_recurrent_burst_v1"',
                   '"schema": "q299d11_receiver_diagnostic_v1", "instrumented": True',
                   "schema")


def main():
    root = Path("btc_eth_terminal")
    paths = [
        (root / "scripts/btc_eth_multiday_v20.mjs", collector),
        (root / "tests/q292_dual_source_mock.mjs", fixture),
        (root / "scripts/q299d_recurrent_burst.py", harness),
    ]
    outputs = [(p, fn(p.read_text())) for p, fn in paths]
    for p, data in outputs:
        p.write_text(data)
    print("D11_EXACT_ANCHORS_PASS")


if __name__ == "__main__":
    main()
