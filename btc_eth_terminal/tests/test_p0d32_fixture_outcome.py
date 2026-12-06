"""Exactly four outcomes; no market or runtime capabilities."""

import unittest
from dataclasses import replace

from p0d32_fixture_outcome import FixtureTimeline, classify_fixture_outcome
from p0d32_offline_policy import HARD_NS, NS, READY_NS, SETUP_NS

START = 10 * NS
READY = START + SETUP_NS - 1
FULL = FixtureTimeline(START, READY, READY + READY_NS, READY + READY_NS + NS)
EARLY = FixtureTimeline(START, READY, READY + READY_NS - 1, READY + READY_NS + NS)
CLOSE = {
    "shutdown": "TERM_REAPED",
    "session_empty": True,
    "exit_status": 0,
    "elapsed_ns": NS,
}


def producer(code, detail=None):
    summary = {
        "manifest_present": True,
        "finished": True,
        "finish_codes": ["P0F4_FIRST_SOURCE_FAULT"],
        "producer_fault_codes": [code],
    }
    if detail is not None:
        summary["duplicate_snapshot"] = detail
    return summary


class FixtureOutcomeTests(unittest.TestCase):
    def check(self, expected, subtype=None, **kwargs):
        values = {
            "timeline": FULL,
            "first_stop": "D32_READY_HORIZON",
            "sealed_verified": True,
            "continuity_verified": True,
            "close": CLOSE,
        } | kwargs
        result = classify_fixture_outcome(**values)
        self.assertEqual(
            result,
            {
                "outcome": expected,
                "observed_subtype": subtype,
                "synthetic_only": True,
                "historical_root_cause_confirmed": False,
                "market_observation_verified": False,
                "execution_ready": False,
            },
        )

    def test_only_exact_verified_horizon_can_say_no_recurrence(self):
        self.check("NO_RECURRENCE")
        self.check("EVIDENCE_UNVERIFIED", timeline=EARLY)
        self.check("EVIDENCE_UNVERIFIED", continuity_verified=False)
        self.check("EVIDENCE_UNVERIFIED", continuity_verified=1)
        self.check("EVIDENCE_UNVERIFIED", sealed_verified=1)

    def test_short_run_is_not_no_recurrence(self):
        self.check("DURATION_NOT_REACHED", timeline=EARLY, first_stop="D32_RSS_FENCE")
        self.check("EVIDENCE_UNVERIFIED", timeline=FULL, first_stop="D32_RSS_FENCE")
        self.check(
            "EVIDENCE_UNVERIFIED",
            timeline=EARLY,
            first_stop="D32_DISK_FENCE",
            producer=producer("P0F4_OPEN_CALLBACK_REPEAT"),
        )

    def test_setup_timeout_must_be_real_and_without_ready(self):
        t = FixtureTimeline(START, None, START + SETUP_NS, START + SETUP_NS + NS)
        self.check("DURATION_NOT_REACHED", timeline=t, first_stop="D32_SETUP_TIMEOUT")
        self.check(
            "EVIDENCE_UNVERIFIED", timeline=EARLY, first_stop="D32_SETUP_TIMEOUT"
        )
        self.check(
            "EVIDENCE_UNVERIFIED",
            timeline=replace(t, fence_ns=t.fence_ns - 1),
            first_stop="D32_SETUP_TIMEOUT",
        )

    def test_deadline_clock_and_shutdown_contradictions_refuse(self):
        for timeline in (
            replace(FULL, reaped_ns=START + HARD_NS),
            replace(FULL, ready_ns=True),
            replace(FULL, ready_ns=START + SETUP_NS),
            replace(FULL, fence_ns=START - 1),
            replace(FULL, reaped_ns=FULL.fence_ns + 30 * NS),
        ):
            with self.subTest(timeline=timeline):
                self.check("EVIDENCE_UNVERIFIED", timeline=timeline)
        for changes in (
            {"exit_status": False},
            {"elapsed_ns": True},
            {"session_empty": 1},
            {"elapsed_ns": NS + 1},
            {"shutdown": "KILL_REAPED"},
        ):
            self.check("EVIDENCE_UNVERIFIED", close=CLOSE | changes)

    def test_transport_and_duplicate_are_not_conflated(self):
        args = {"timeline": EARLY, "first_stop": "D32_SOURCE_FAULT"}
        for code in ("P0F4_OPEN_CALLBACK_REPEAT", "P0F4_SUBSCRIBE_SEND_FAILED"):
            self.check("FAULT_CLASSIFIED", code, producer=producer(code), **args)
        for kind in ("WITHIN_ONE_ENVELOPE", "AFTER_COMMITTED_SNAPSHOT"):
            detail = {
                "product": "ETH-USD",
                "kind": kind,
                "network_root_cause_proven": False,
            }
            self.check(
                "FAULT_CLASSIFIED",
                kind,
                producer=producer("DUP_SNAPSHOT", detail),
                **args,
            )
            self.check(
                "EVIDENCE_UNVERIFIED",
                producer=producer("P0F4_OPEN_CALLBACK_REPEAT", detail),
                **args,
            )
            self.check(
                "EVIDENCE_UNVERIFIED",
                producer=producer(
                    "DUP_SNAPSHOT", detail | {"network_root_cause_proven": True}
                ),
                **args,
            )
        self.check("EVIDENCE_UNVERIFIED", producer=producer("DUP_SNAPSHOT"), **args)
        self.check("EVIDENCE_UNVERIFIED", producer=producer("UNKNOWN"), **args)
