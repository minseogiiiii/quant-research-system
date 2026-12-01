"""Audit CPU counters without changing any receiver-time qualification gate."""

from q299d2_phase_attribution import PHASES, audit_phase

CPU_PHASES = tuple(p for p in PHASES if p != "receive")
RESOURCE_KEYS = (
    "voluntaryContextSwitches", "involuntaryContextSwitches",
    "majorPageFault", "minorPageFault",
)


def counter(value):
    if type(value) is not int or not 0 <= value <= 2**53 - 1:
        raise ValueError("Q299D4_BAD_COUNTER")
    return value


def audit_cpu(offered, records):
    result = audit_phase(offered, records)
    cpu = offered.get("cpu_trace")
    if not isinstance(cpu, list) or len(cpu) != 3:
        raise ValueError("Q299D4_TRACE_INCOMPLETE")
    rows = []
    prior = None
    for trace, phase in zip(cpu, offered["phase_trace"], strict=True):
        if not isinstance(trace, dict) or set(trace) != {
            "sequence", "thread_us", "process_us", "resource_delta"
        } or trace["sequence"] != phase["sequence"]:
            raise ValueError("Q299D4_SEQUENCE_JOIN")
        thread, resource = trace["thread_us"], trace["resource_delta"]
        if (not isinstance(thread, dict) or set(thread) != set(CPU_PHASES)
                or not isinstance(resource, dict)
                or set(resource) != set(RESOURCE_KEYS)):
            raise ValueError("Q299D4_TRACE_SCHEMA")
        samples = [counter(thread[p]) for p in CPU_PHASES]
        if samples != sorted(samples):
            raise ValueError("Q299D4_CPU_COUNTER_REGRESSION")
        segments = {
            f"{a}_to_{b}_us": thread[b] - thread[a]
            for a, b in zip(CPU_PHASES[:-1], CPU_PHASES[1:], strict=True)
        }
        wall_ns = int(phase["callback_return"]) - int(phase["offer"])
        thread_us = samples[-1] - samples[0]
        rows.append({
            "sequence": trace["sequence"],
            "thread_cpu_us": thread_us,
            "process_cpu_us": counter(trace["process_us"]),
            "callback_wall_ns": wall_ns,
            "wall_minus_thread_cpu_ns": wall_ns - 1000 * thread_us,
            "thread_cpu_segments": segments,
            "resource_delta": {key: counter(resource[key])
                               for key in RESOURCE_KEYS},
            "adjacent_receive_gap_ns": None if prior is None else (
                int(phase["receive"]) - int(prior["receive"])),
            "inter_callback_gap_ns": None if prior is None else (
                int(phase["offer"]) - int(prior["callback_return"])),
        })
        prior = phase
    result["cpu_diagnostic"] = {
        "frames": rows,
        "thread_cpu_includes_probe_overhead": True,
        "process_cpu_can_exceed_wall_due_to_multiple_threads": True,
        "wall_minus_thread_cpu_is_not_a_scheduler_or_io_measurement": True,
        "gc_pause_attributed": False,
        "qualification_evidence": False,
    }
    return result
