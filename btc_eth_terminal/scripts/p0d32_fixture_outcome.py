"""Project already-verified synthetic witnesses into non-authorizing outcomes.

This is not a raw-evidence verifier or live entry point. Callers must independently
pin the archive and clocks; producer data comes from the bounded existing parser.
"""

from dataclasses import dataclass

from p0d32_offline_policy import FENCE_NS, HARD_NS, NS, READY_NS, SETUP_NS

_EARLY = frozenset(
    {
        "D32_SETUP_TIMEOUT",
        "D32_DISK_FENCE",
        "D32_RSS_FENCE",
        "D32_BYTE_FENCE",
        "D32_MESSAGE_FENCE",
        "D32_FRAME_FENCE",
    }
)
_TRANSPORT = frozenset(
    {
        "P0F4_OPEN_CALLBACK_REPEAT",
        "P0D10_OPEN_CALLBACK_REPEAT",
        "P0F4_SUBSCRIBE_SEND_FAILED",
    }
)


@dataclass(frozen=True)
class FixtureTimeline:
    start_ns: int
    ready_ns: int | None
    fence_ns: int
    reaped_ns: int


def _fault_subtype(summary):
    if (
        type(summary) is not dict
        or summary.get("manifest_present") is not True
        or summary.get("finished") is not True
        or summary.get("finish_codes") != ["P0F4_FIRST_SOURCE_FAULT"]
    ):
        return None
    codes = summary.get("producer_fault_codes")
    if type(codes) is not list or len(codes) != 1 or type(codes[0]) is not str:
        return None
    (code,) = codes
    detail = summary.get("duplicate_snapshot")
    if code in _TRANSPORT and "duplicate_snapshot" not in summary:
        return code
    if (
        code == "DUP_SNAPSHOT"
        and type(detail) is dict
        and (
            detail.keys() == {"product", "kind", "network_root_cause_proven"}
            and detail["product"] in ("BTC-USD", "ETH-USD")
            and detail["kind"] in ("WITHIN_ONE_ENVELOPE", "AFTER_COMMITTED_SNAPSHOT")
            and detail["network_root_cause_proven"] is False
        )
    ):
        return detail["kind"]
    return None


def _outcome_code(
    timeline, first_stop, sealed_verified, continuity_verified, close, producer
):
    if type(timeline) is not FixtureTimeline or type(first_stop) is not str:
        return "EVIDENCE_UNVERIFIED", None
    start, ready, fence, reaped = (
        timeline.start_ns,
        timeline.ready_ns,
        timeline.fence_ns,
        timeline.reaped_ns,
    )
    clocks = (start, fence, reaped) if ready is None else (start, ready, fence, reaped)
    if not all(type(v) is int and 0 <= v < 2**63 for v in clocks):
        return "EVIDENCE_UNVERIFIED", None
    if (
        not start <= fence <= reaped < start + HARD_NS
        or fence > start + FENCE_NS
        or reaped - fence >= 30 * NS
        or ready is not None
        and not (start <= ready <= fence and ready < start + SETUP_NS)
        or sealed_verified is not True
        or type(continuity_verified) is not bool
        or type(close) is not dict
        or close.get("session_empty") is not True
        or close.get("shutdown") != "TERM_REAPED"
        or type(close.get("exit_status")) is not int
        or close["exit_status"] not in (0, 2)
        or type(close.get("elapsed_ns")) is not int
        or not 0 <= close["elapsed_ns"] <= reaped - fence
    ):
        return "EVIDENCE_UNVERIFIED", None
    if (
        ready is None
        and fence - start >= SETUP_NS
        and first_stop != "D32_SETUP_TIMEOUT"
    ):
        return "EVIDENCE_UNVERIFIED", None
    full = ready is not None and fence - ready >= READY_NS
    if first_stop == "D32_READY_HORIZON":
        if full and continuity_verified and producer is None:
            return "NO_RECURRENCE", None
    elif full:
        # A first intake fault attributed after the horizon contradicts the
        # already-mandatory intake fence, so do not reinterpret it as a pass.
        return "EVIDENCE_UNVERIFIED", None
    elif first_stop == "D32_SOURCE_FAULT":
        subtype = _fault_subtype(producer)
        if subtype is not None:
            return "FAULT_CLASSIFIED", subtype
    elif first_stop in _EARLY and producer is None:
        if first_stop == "D32_SETUP_TIMEOUT" and (
            ready is not None or fence - start < SETUP_NS
        ):
            return "EVIDENCE_UNVERIFIED", None
        return "DURATION_NOT_REACHED", None
    return "EVIDENCE_UNVERIFIED", None


def classify_fixture_outcome(
    *, timeline, first_stop, sealed_verified, continuity_verified, close, producer=None
):
    """Return sanitized labels for synthetic witnesses only, never authority."""
    code, subtype = _outcome_code(
        timeline, first_stop, sealed_verified, continuity_verified, close, producer
    )
    return {
        "outcome": code,
        "observed_subtype": subtype,
        "synthetic_only": True,
        "historical_root_cause_confirmed": False,
        "market_observation_verified": False,
        "execution_ready": False,
    }
