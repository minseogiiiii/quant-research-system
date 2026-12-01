"""D4 adds bounded CPU counters to the already validated D2 synthetic probe."""
from pathlib import Path

from q299d2_instrument import collector, replace_once
from q299d2_instrument import fixture as phase_fixture


def fixture(source):
    source = phase_fixture(source)
    source = replace_once(
        source, "   const phaseTrace=[];",
        """   const phaseTrace=[], cpuTrace=[];
   if(typeof process.threadCpuUsage!=='function')
    throw Error('Q299D4_THREAD_CPU_UNAVAILABLE');
   const totalCPU=()=>{const x=process.threadCpuUsage();return x.user+x.system;};
   const resourceKeys=['voluntaryContextSwitches','involuntaryContextSwitches',
    'majorPageFault','minorPageFault'];""", "d4_start")
    source = replace_once(
        source, "    const trace={sequence:seq};",
        """    const trace={sequence:seq}, thread={};
    const processStart=process.cpuUsage(), resourceStart=process.resourceUsage();
    thread.offer=totalCPU();""", "d4_cpu_start")
    source = replace_once(
        source, "      trace[key]=stamp??process.hrtime.bigint().toString();",
        """      trace[key]=stamp??process.hrtime.bigint().toString();
      // Receive is a retrospective timestamp recorded after JSON.parse.
      // Do not attach a post-parse CPU sample to that earlier time.
      if(key!=='receive')thread[key]=totalCPU();""", "d4_cpu_hook")
    source = replace_once(
        source, "    phaseTrace.push(trace);",
        """    thread.callback_return=totalCPU();
    const cpu=process.cpuUsage(processStart), resource=process.resourceUsage();
    cpuTrace.push({sequence:seq,thread_us:thread,process_us:cpu.user+cpu.system,
     resource_delta:Object.fromEntries(resourceKeys.map(
      key=>[key,resource[key]-resourceStart[key]]))});
    phaseTrace.push(trace);""", "d4_cpu_end")
    return replace_once(
        source, "phase_trace:phaseTrace,",
        "phase_trace:phaseTrace,cpu_trace:cpuTrace,", "d4_receipt")


def main():
    root = Path("btc_eth_terminal")
    c = root / "scripts/btc_eth_multiday_v20.mjs"
    f = root / "tests/q292_dual_source_mock.mjs"
    collector_text = collector(c.read_text())
    fixture_text = fixture(f.read_text())
    c.write_text(collector_text)
    f.write_text(fixture_text)
    print("Q299D4_EXACT_ANCHORS_PASS")


if __name__ == "__main__":
    main()
