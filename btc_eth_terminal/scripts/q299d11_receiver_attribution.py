"""Bounded diagnostic only: receiver-time and thread CPU evidence."""
PHASES = ("offer", "receive", "parsed", "validated", "envelope", "submitted",
          "returned")
CPU_PHASES = tuple(p for p in PHASES if p != "receive")


def require(condition):
    if not condition:
        raise ValueError("D11_TRACE_CONTRACT")


def timestamp(value):
    require(isinstance(value, str) and value.isascii() and value.isdecimal()
            and len(value) <= 20)
    return int(value)


def attribute(offered, records):
    traces = offered.get("d11_trace")
    require(isinstance(traces, list) and len(traces) == 3)
    first = offered["first_sequence"]
    require(set(records) == set(range(first, first + 3)))
    result = []
    prior = None
    for i, trace in enumerate(traces):
        sequence = first + i
        require(trace["sequence"] == sequence)
        wall, cpu = trace["wall"], trace["cpu"]
        require(set(wall) == set(PHASES) and set(cpu) == set(CPU_PHASES))
        times = {p: timestamp(wall[p]) for p in PHASES}
        ticks = [times[p] for p in PHASES]
        counts = [cpu[p] for p in CPU_PHASES]
        require(all(type(v) is int and 0 <= v < 2**53 for v in counts))
        require(ticks == sorted(ticks) and counts == sorted(counts))
        require(times["receive"] == records[sequence][0])
        require(prior is None or times["offer"] >= prior["returned"])
        spans = {}
        for a, b in zip(CPU_PHASES[:-1], CPU_PHASES[1:], strict=True):
            elapsed = times[b] - times[a]
            used = (cpu[b] - cpu[a]) * 1000
            spans[a + "_to_" + b] = {
                "wall_ns": elapsed, "thread_cpu_ns": used,
                "residual_ns": elapsed - used,
            }
        result.append({
            "sequence": sequence, "bytes": records[sequence][1],
            "receive_ns": times["receive"], "spans": spans,
            "callback_wall_ns": times["returned"] - times["offer"],
            "callback_cpu_ns": (cpu["returned"] - cpu["offer"]) * 1000,
            "adjacent_receive_gap_ns": None if prior is None else (
                times["receive"] - prior["receive"]),
            "between_callback_gap_ns": None if prior is None else (
                times["offer"] - prior["returned"]),
        })
        prior = times
    return {"frames": result, "qualification_evidence": False,
            "same_process_synchronous_fixture": True,
            "residual_is_not_scheduler_or_io_measurement": True}
