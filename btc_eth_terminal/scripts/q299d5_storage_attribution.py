"""Bind ordered, nonoverlapping storage operations to the D4 measured interval."""

from q299d4_cpu_attribution import audit_cpu, counter

LABELS = (
    "statfs", "chunk_fsync", "chunk_close", "chunk_rename",
    "chunk_dir_open", "chunk_dir_fsync", "chunk_dir_close", "chunk_digest",
    "manifest_open", "manifest_serialize", "manifest_write", "manifest_fsync",
    "manifest_close", "manifest_rename", "manifest_dir_open",
    "manifest_dir_fsync", "manifest_dir_close", "chunk_open",
)
ROTATION = LABELS[1:]


def stamp(value):
    if (not isinstance(value, str) or not value.isascii()
            or not value.isdigit() or len(value) > 20):
        raise ValueError("Q299D5_TIMESTAMP")
    return int(value)


def audit_storage(offered, records):
    result = audit_cpu(offered, records)
    trace = offered.get("storage_trace")
    if not isinstance(trace, list) or len(trace) != 3:
        raise ValueError("Q299D5_TRACE_INCOMPLETE")
    frames = []
    for frame, phase in zip(trace, offered["phase_trace"], strict=True):
        if (not isinstance(frame, dict) or set(frame) != {"sequence", "operations"}
                or frame["sequence"] != phase["sequence"]):
            raise ValueError("Q299D5_SEQUENCE_JOIN")
        operations = frame["operations"]
        if not isinstance(operations, list) or not 1 <= len(operations) <= 32:
            raise ValueError("Q299D5_OPERATION_COUNT")
        labels = []
        rows = []
        begin, end = stamp(phase["envelope"]), stamp(phase["write_start"])
        previous = begin
        for row in operations:
            if not isinstance(row, dict) or set(row) != {
                "label", "start", "end", "cpu_us"
            } or row["label"] not in LABELS:
                raise ValueError("Q299D5_OPERATION_SCHEMA")
            start, stop = stamp(row["start"]), stamp(row["end"])
            if not previous <= start <= stop <= end:
                raise ValueError("Q299D5_OPERATION_ORDER_OR_BOUNDS")
            previous = stop
            labels.append(row["label"])
            rows.append({"label": row["label"], "wall_ns": stop - start,
                         "thread_cpu_us": counter(row["cpu_us"])})
        # The initial open and a rotation may occur in the same append only
        # if an empty chunk were already nonempty, which is impossible.
        if tuple(labels) not in (
            ("statfs",), ("statfs", "chunk_open"), ("statfs", *ROTATION)
        ):
            raise ValueError("Q299D5_STORAGE_CONTRACT")
        total = sum(r["wall_ns"] for r in rows)
        frames.append({
            "sequence": frame["sequence"], "operations": rows,
            "interval_wall_ns": end - begin,
            "unattributed_wall_ns": end - begin - total,
            "rotation": tuple(labels) == ("statfs", *ROTATION),
        })
    result["storage_diagnostic"] = {
        "frames": frames, "qualification_evidence": False,
        "fsync_wall_time_is_not_pure_device_latency": True,
        "durability_order_unchanged": True,
    }
    return result
