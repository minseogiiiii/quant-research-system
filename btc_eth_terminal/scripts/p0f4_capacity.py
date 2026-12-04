"""Shared F4 capacity calculation. Counters are offline, not a live collector."""

from __future__ import annotations

from p0e4_quarantine_audit import MAX_BYTES as QUARANTINE_BYTES
from p0e4_quarantine_audit import MAX_MESSAGES as QUARANTINE_MESSAGES
from p0f2_live_observer import MAX_BYTES as TAP_BYTES
from p0f2_live_observer import MAX_LINE as TAP_LINE
from p0f2_live_observer import MAX_MESSAGES as TAP_MESSAGES
from p0f3_http_sse import MAX_FRAME, MAX_ROWS, MAX_STREAM_BYTES
from p0f4_offline_policy import DURATION, NS, PolicyRejected, exact_int, need
from q293_long_policy import budgets
from v36_live_engine import MAX_LINE as ENGINE_LINE
from v36_live_engine import MAX_RETAINED, MAX_WIRE, SAMPLE_MS
from v36_live_gateway import MAX_EVENTS_PER_BURST, MAX_STREAM_SECONDS

# Aggregate read from the independently pinned F3/A4 evidence (run 47295500365).
F3_COUNTS = (185_066_685_109, 8_682, 46_834_068)


def capacity(duration=DURATION):
    wire, archive = budgets(duration)
    line_bytes = min(ENGINE_LINE, TAP_LINE)
    archive_bytes = min(archive, TAP_BYTES, QUARANTINE_BYTES)
    return {
        "duration_seconds": duration,
        "encoded_line_bytes": line_bytes,
        "raw_frame_bytes": min(MAX_WIRE, line_bytes),
        "total_encoded_line_bytes": archive_bytes,
        "total_raw_frame_bytes": min(wire, archive_bytes),
        "messages": min(TAP_MESSAGES, QUARANTINE_MESSAGES),
        "sse_frame_bytes": MAX_FRAME,
        "sse_stream_bytes": MAX_STREAM_BYTES,
        "sse_ledger_rows_per_product": MAX_ROWS,
        "sse_burst_rows": min(MAX_EVENTS_PER_BURST, MAX_RETAINED),
        "sse_recent_states_per_product": MAX_RETAINED,
        "sse_max_connection_seconds": MAX_STREAM_SECONDS,
        "engine_sample_period_ms": SAMPLE_MS,
    }


def f3_projection(duration=DURATION):
    """Constant-rate reference, never admission or a worst-case estimate."""
    cap = capacity(duration)
    span, messages, lines = F3_COUNTS

    def ceil_rate(n):
        return (n * duration * NS + span - 1) // span

    projected_bytes = ceil_rate(lines)
    return {
        "projected_encoded_line_bytes": projected_bytes,
        "projected_messages": ceil_rate(messages),
        "encoded_line_headroom_bytes": cap["total_encoded_line_bytes"]
        - projected_bytes,
        "extrapolation_only": True,
        "live_30m_approved": False,
    }


class SourceLedger:
    """Constant-space streaming budget for already measured raw/encoded lengths."""

    def __init__(self, duration=DURATION):
        self.limits = capacity(duration)
        self.messages = self.wire_bytes = self.line_bytes = 0
        self.rejection = None

    def accept(self, wire_bytes, line_bytes):
        need(self.rejection is None, "ENVELOPE_ALREADY_REJECTED")
        lim = self.limits
        try:
            exact_int(line_bytes, 2, lim["encoded_line_bytes"], "ENVELOPE_LINE")
            exact_int(
                wire_bytes,
                1,
                min(line_bytes - 1, lim["raw_frame_bytes"]),
                "ENVELOPE_RAW_FRAME",
            )
            exact_int(self.messages + 1, 1, lim["messages"], "ENVELOPE_MESSAGES")
            exact_int(
                self.wire_bytes + wire_bytes,
                1,
                lim["total_raw_frame_bytes"],
                "ENVELOPE_RAW_TOTAL",
            )
            exact_int(
                self.line_bytes + line_bytes,
                1,
                lim["total_encoded_line_bytes"],
                "ENVELOPE_LINE_TOTAL",
            )
        except PolicyRejected as exc:
            self.rejection = str(exc)
            raise
        self.messages += 1
        self.wire_bytes += wire_bytes
        self.line_bytes += line_bytes

    def seal(self):
        need(self.rejection is None and self.messages > 0, "ENVELOPE_SEAL_DENIED")
        return {
            "messages": self.messages,
            "raw_frame_bytes": self.wire_bytes,
            "encoded_line_bytes": self.line_bytes,
            "live_capture_approved": False,
        }
