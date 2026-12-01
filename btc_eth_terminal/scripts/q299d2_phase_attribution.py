"""Bounded same-process phase attribution joined to sealed archive timestamps."""
from q299_dual_observer_stress import TARGET_BYTES_100MS
from q298_capacity_stress import Window

PHASES = ("offer", "receive", "parsed", "validated", "envelope",
          "write_start", "write_end", "append_return", "callback_return")


def audit_phase(offered, records):
    traces = offered.get("phase_trace")
    first = offered["first_sequence"]
    if not isinstance(traces, list) or len(traces) != 3 or len(records) != 3:
        raise ValueError("Q299D2_TRACE_INCOMPLETE")
    expected = list(range(first, first + 3))
    if [r.get("sequence") for r in traces] != expected or sorted(records) != expected:
        raise ValueError("Q299D2_SEQUENCE_JOIN")
    offer_window, recv_window = Window(100_000_000), Window(100_000_000)
    rows = []
    previous = None
    for trace in traces:
        seq = trace["sequence"]
        if set(trace) != {"sequence", *PHASES} or any(
            not isinstance(trace[p], str) or not trace[p].isascii()
            or not trace[p].isdigit() or len(trace[p]) > 20 for p in PHASES
        ):
            raise ValueError("Q299D2_TRACE_SCHEMA")
        stamps = [int(trace[p]) for p in PHASES]
        if stamps != sorted(stamps) or (previous is not None and stamps[0] < previous):
            raise ValueError("Q299D2_TRACE_ORDER")
        previous = stamps[-1]
        receive, size = records[seq]
        if stamps[1] != receive:
            raise ValueError("Q299D2_ARCHIVE_RECEIVE_MISMATCH")
        offer_window.add(stamps[0], size)
        recv_window.add(stamps[1], size)
        rows.append({
            "sequence": seq,
            "archive_bytes": size,
            "offer_to_receive_ns": stamps[1] - stamps[0],
            "receive_to_parse_ns": stamps[2] - stamps[1],
            "parse_to_validated_ns": stamps[3] - stamps[2],
            "validated_to_envelope_ns": stamps[4] - stamps[3],
            "envelope_to_write_start_ns": stamps[5] - stamps[4],
            "write_ns": stamps[6] - stamps[5],
            "write_to_append_return_ns": stamps[7] - stamps[6],
            "append_to_callback_return_ns": stamps[8] - stamps[7],
            "callback_total_ns": stamps[8] - stamps[0],
            "offer_offset_ns": stamps[0] - int(traces[0]["offer"]),
            "receive_offset_ns": stamps[1] - int(traces[0]["receive"]),
        })
    offered_bytes = offer_window.report()["max_bytes"]
    received_bytes = recv_window.report()["max_bytes"]
    return {
        "frames": rows, "offer_large_bytes_100ms": offered_bytes,
        "receive_large_bytes_100ms": received_bytes,
        "large_only_target_met": received_bytes >= TARGET_BYTES_100MS,
        "clock": "same_node_process_hrtime",
        "transport": "synchronous_fixture_callbacks_not_real_network",
        "write_end_is_not_fsync": True,
        "qualification_evidence": False,
    }
