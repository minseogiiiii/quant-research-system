"""Pure fence policy for the proposed D32 diagnostic; no launcher or I/O."""

NS = 1_000_000_000
SETUP_NS = 45 * NS
READY_NS = 1800 * NS
FENCE_NS = 1890 * NS
HARD_NS = 1920 * NS
BUDGET = 500_000_000
FRAME = 9_000_000
MESSAGES = 200_000
RSS = 512 * 1024**2
RESERVE = 4 * 1024**3
PREFLIGHT = 6_988_709_120


def _natural(*items):
    return all(type(v) is int and 0 <= v < 2**63 for v in items)


def clock_fence(start_ns, now_ns, ready_ns=None):
    """A non-None code fences intake; elapsed is on an independent parent clock.

    ready_ns is only admissible after independent durable dual-book proof.
    This pure function does not prove readiness or manage processes.
    """
    if not _natural(start_ns, now_ns) or now_ns < start_ns:
        return "D32_INVALID_CLOCK"
    elapsed = now_ns - start_ns
    if elapsed >= HARD_NS:
        return "D32_HARD_TIMEOUT"
    if elapsed >= FENCE_NS:
        return "D32_WALL_FENCE"
    if ready_ns is None:
        return "D32_SETUP_TIMEOUT" if elapsed >= SETUP_NS else None
    if (
        not _natural(ready_ns)
        or not start_ns <= ready_ns <= now_ns
        or ready_ns - start_ns >= SETUP_NS
    ):
        return "D32_INVALID_READY_CLOCK"
    return "D32_READY_HORIZON" if now_ns - ready_ns >= READY_NS else None


def startup_fence(free_bytes):
    """Pass only the actual scratch-volume measurement supplied by the caller."""
    if not _natural(free_bytes) or free_bytes < PREFLIGHT:
        return "D32_PREFLIGHT_DISK"
    return None


def intake_fence(*, raw, archived, messages, rss, free_bytes, next_raw, next_line):
    """Evaluate prospective use before writing one record; no truncation."""
    if not _natural(raw, archived, messages, rss, free_bytes, next_raw, next_line):
        return "D32_INVALID_COUNTER"
    if raw > archived or not 0 < next_raw <= next_line:
        return "D32_INVALID_COUNTER"
    if rss >= RSS:
        return "D32_RSS_FENCE"
    if next_line > FRAME:
        return "D32_FRAME_FENCE"
    if messages >= MESSAGES:
        return "D32_MESSAGE_FENCE"
    if raw + next_raw > BUDGET or archived + next_line > BUDGET:
        return "D32_BYTE_FENCE"
    if free_bytes - next_line < RESERVE:
        return "D32_DISK_FENCE"
    return None
