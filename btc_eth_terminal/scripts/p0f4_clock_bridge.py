"""Bracket a synthetic worker's Node monotonic clock against the parent clock."""

from __future__ import annotations

import os
import re
import stat
import time

from p0f4_offline_policy import NS, need


class FixtureClock:
    def __init__(self, work, started_ns):
        self.work = work
        self.started_ns = started_ns
        self.anchors = {}
        self.names = ("start", "exit")

    def poll(self):
        for name in self.names:
            if name in self.anchors:
                continue
            try:
                fd = os.open(
                    self.work / f".p0f4-clock-{name}",
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                )
            except FileNotFoundError:
                continue
            with os.fdopen(fd, "rb") as f:
                need(stat.S_ISREG(os.fstat(f.fileno()).st_mode), "CLOCK_MARKER_FILE")
                raw = f.read(24)
            after = time.monotonic_ns()
            need(re.fullmatch(rb"[1-9][0-9]{0,18}", raw) is not None,
                 "CLOCK_MARKER_VALUE")
            # The sample precedes the atomic rename. An absent probe only
            # bounds rename, not sampling, so do not use it as a lower clock
            # bound. Both events are after Popen; the start upper bound is
            # deliberately tight. Exit is checked for sequence and elapsed time.
            self.anchors[name] = (self.started_ns, after, int(raw))

    def seal(self, end_ns):
        need(set(self.anchors) == {"start", "exit"}, "CLOCK_MARKERS_REQUIRED")
        start_lo, start_hi, node_start = self.anchors["start"]
        _, exit_hi, node_end = self.anchors["exit"]
        need(node_start < node_end, "CLOCK_MARKER_ORDER")
        need(start_hi - start_lo <= NS, "CLOCK_START_UNCERTAINTY")
        need(start_hi <= end_ns and start_hi <= exit_hi, "CLOCK_END_OBSERVATION")
        # Node exit marker is synchronous, and the process has been waited.
        # Use the upper bound from the observed exit, not a point estimate.
        lo = start_lo - node_start
        hi = min(start_hi - node_start, min(end_ns, exit_hi) - node_end)
        need(lo <= hi, "CLOCK_INTERVAL_EMPTY")
        return {
            "node_start_ns": node_start, "node_exit_ns": node_end,
            "offset_lower_ns": lo, "offset_upper_ns": hi,
            "os_start_ns": self.started_ns, "os_exit_observed_ns": end_ns,
        }


def verify_span(clock, ready, last):
    need(clock["node_start_ns"] <= ready < last < clock["node_exit_ns"],
         "CLOCK_CAPTURE_ORDER")
    lo, hi = clock["offset_lower_ns"], clock["offset_upper_ns"]
    need(
        0 <= hi - lo <= NS
        and clock["os_start_ns"] <= ready + lo
        and last + hi <= clock["os_exit_observed_ns"],
        "CLOCK_CAPTURE_OUTSIDE_PROCESS",
    )
    return {
        "ready_lower_ns": ready + lo, "ready_upper_ns": ready + hi,
        "last_lower_ns": last + lo, "last_upper_ns": last + hi,
        "offset_uncertainty_ns": hi - lo,
    }
