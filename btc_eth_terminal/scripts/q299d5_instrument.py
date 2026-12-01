"""Storage syscall timing in a disposable synthetic checkout, never production."""
from pathlib import Path

import q299d2_instrument as phase_probe
import q299d4_instrument as cpu_probe


def collector(source):
    source = phase_probe.collector(source)
    replacements = [
        ("function syncDirectory(dir){",
         """function q299d5Call(label,action){
 const sink=syntheticFixture?globalThis.__q299d5Storage:null;
 if(!sink)return action();
 const begin=process.hrtime.bigint(), cpu=process.threadCpuUsage();
 try{return action();}finally{
  const end=process.hrtime.bigint(), delta=process.threadCpuUsage(cpu);
  sink(label,begin.toString(),end.toString(),delta.user+delta.system);
 }
}
function syncDirectory(dir){const role=dir===chunksDir?'chunk_dir':'manifest_dir';"""),
        ("const handle=fs.openSync(dir,fs.constants.O_RDONLY);",
         "const handle=q299d5Call(role+'_open',"
         "()=>fs.openSync(dir,fs.constants.O_RDONLY));"),
        ("try{fs.fsyncSync(handle);}finally{fs.closeSync(handle);}",
         "try{q299d5Call(role+'_fsync',()=>fs.fsyncSync(handle));}"
         "finally{q299d5Call(role+'_close',()=>fs.closeSync(handle));}"),
        ("const stat=fs.statfsSync(root,{bigint:true});",
         "const stat=q299d5Call('statfs',()=>fs.statfsSync(root,{bigint:true}));"),
        ("function timedFsync(handle){const start=process.hrtime.bigint();"
         "fs.fsyncSync(handle);",
         "function timedFsync(handle,role){const start=process.hrtime.bigint();"
         "q299d5Call(role,()=>fs.fsyncSync(handle));"),
        ("const fd=fs.openSync(temp,'wx');",
         "const fd=q299d5Call('manifest_open',()=>fs.openSync(temp,'wx'));"),
        ("fs.writeSync(fd,JSON.stringify(meta,null,2)+'\\n');timedFsync(fd);",
         "const payload=q299d5Call('manifest_serialize',"
         "()=>JSON.stringify(meta,null,2)+'\\n');"
         "q299d5Call('manifest_write',()=>fs.writeSync(fd,payload));"
         "timedFsync(fd,'manifest_fsync');"),
        ("finally{fs.closeSync(fd);}fs.renameSync(temp,manifestPath);",
         "finally{q299d5Call('manifest_close',()=>fs.closeSync(fd));}"
         "q299d5Call('manifest_rename',()=>fs.renameSync(temp,manifestPath));"),
        ("timedFsync(fd);fs.closeSync(fd);fd=null;",
         "timedFsync(fd,'chunk_fsync');"
         "q299d5Call('chunk_close',()=>fs.closeSync(fd));fd=null;"),
        ("fs.renameSync(part,final);syncDirectory(chunksDir);",
         "q299d5Call('chunk_rename',()=>fs.renameSync(part,final));"
         "syncDirectory(chunksDir);"),
        ("chunk.archive_sha256=chunk.digest.digest('hex');",
         "chunk.archive_sha256=q299d5Call('chunk_digest',"
         "()=>chunk.digest.digest('hex'));"),
        ("fd=fs.openSync(part,'wx');",
         "fd=q299d5Call('chunk_open',()=>fs.openSync(part,'wx'));"),
    ]
    for index, (before, after) in enumerate(replacements):
        source = phase_probe.replace_once(
            source, before, after, f"d5_collector_{index}")
    return source


def fixture(source):
    source = cpu_probe.fixture(source)
    source = phase_probe.replace_once(
        source, "const phaseTrace=[], cpuTrace=[];",
        "const phaseTrace=[], cpuTrace=[], storageTrace=[];", "d5_start")
    source = phase_probe.replace_once(
        source, "    const trace={sequence:seq}, thread={};",
        """    const trace={sequence:seq}, thread={}, operations=[];
    globalThis.__q299d5Storage=(label,start,end,cpu_us)=>{
     if(operations.length>=32)throw Error('Q299D5_TRACE_CAP');
     operations.push({label,start,end,cpu_us});
    };""", "d5_hook")
    source = phase_probe.replace_once(
        source, "}finally{delete globalThis.__q299d2Trace;}",
        "}finally{delete globalThis.__q299d2Trace;"
        "delete globalThis.__q299d5Storage;}", "d5_cleanup")
    source = phase_probe.replace_once(
        source, "    phaseTrace.push(trace);",
        "    storageTrace.push({sequence:seq,operations});"
        "\n    phaseTrace.push(trace);", "d5_capture")
    return phase_probe.replace_once(
        source, "cpu_trace:cpuTrace,",
        "cpu_trace:cpuTrace,storage_trace:storageTrace,", "d5_receipt")


def main():
    root = Path("btc_eth_terminal")
    c = root / "scripts/btc_eth_multiday_v20.mjs"
    f = root / "tests/q292_dual_source_mock.mjs"
    collector_text = collector(c.read_text())
    fixture_text = fixture(f.read_text())
    c.write_text(collector_text)
    f.write_text(fixture_text)
    print("Q299D5_EXACT_ANCHORS_PASS")


if __name__ == "__main__":
    main()
