import tempfile
import unittest
from pathlib import Path

from p0d10_diagnostic import BRANCH, REPO, check_arm, run_producer

ARM_ID = "c" * 64
ARM_FILE = f".github/release-evidence/p0d10-diagnostic-{ARM_ID}.json"
BEFORE, AFTER = "a" * 40, "b" * 40


class DiagnosticTests(unittest.TestCase):
    def test_exact_first_push_scope_refuses_retries_widening_and_mutations(self):
        event = {"after": AFTER, "before": BEFORE, "forced": False}
        env = {
            "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push",
            "GITHUB_REPOSITORY": REPO, "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_REF": f"refs/heads/{BRANCH}", "GITHUB_SHA": AFTER,
        }
        arm = {"scope": ARM_ID, "parent": BEFORE, "expires_utc_s": 1700}
        changes = [("A", ARM_FILE)]
        self.assertTrue(
            check_arm(event, env, AFTER, BEFORE, changes, arm, 1000).endswith(ARM_ID)
        )
        for e, context, diff, desc in (
            (event, env | {"GITHUB_RUN_ATTEMPT": "2"}, changes, arm),
            (event | {"forced": True}, env, changes, arm),
            (event, env, changes + [("M", "file")], arm),
            (event, env, changes, arm | {"expires_utc_s": 1000}),
            (event, env, changes, arm | {"orders_enabled": True}),
            (event, env, changes, arm | {"scope": "d" * 64}),
        ):
            with self.assertRaises(ValueError):
                check_arm(e, context, AFTER, BEFORE, diff, desc, 1000)

    def test_strict_diagnostic_quarantines_exact_duplicate_and_redacts_raw(self):
        for fixture, want in (
            ("duplicate", "AFTER_COMMITTED_SNAPSHOT"),
            ("within_envelope", "WITHIN_ONE_ENVELOPE"),
        ):
            with self.subTest(fixture=fixture), tempfile.TemporaryDirectory() as t:
                report = run_producer(Path(t).resolve(), fixture=fixture)
            self.assertEqual(report["open_callbacks"], 1)
            self.assertEqual(report["subscription_sends"], 3)
            self.assertEqual(report["reconnect_limit"], 0)
            self.assertFalse(report["raw_published"])
            self.assertFalse(report["root_cause_proven"])
            self.assertFalse(report["qualification_verified"])
            self.assertFalse(report["orders_enabled"])
            self.assertEqual(report["producer"]["duplicate_snapshot"]["kind"], want)

    def test_first_normal_dual_snapshot_is_not_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            report = run_producer(Path(t).resolve(), fixture="clean")
        self.assertFalse(report["process_timed_out"])
        self.assertTrue(report["finished"])
        self.assertEqual(report["open_callbacks"], 1)
        self.assertEqual(report["subscription_acknowledgements"], 1)
        self.assertEqual(report["accepted_snapshot_envelopes"], 1)
        self.assertGreater(report["heartbeat_count"], 0)
        self.assertEqual(report["producer"]["finish_codes"], ["DURATION_REACHED"])
        self.assertNotIn("duplicate_snapshot", report["producer"])
