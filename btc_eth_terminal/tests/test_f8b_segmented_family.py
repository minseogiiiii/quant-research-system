"""Actual H6 native Parquet replay, not fabricated return matrices."""
import copy
import hashlib
import tempfile
import unittest
from pathlib import Path

from f8b_segmented_family import analyze, run_study
from h1_streaming_parquet import convert
from h2_native_benchmark import BASE, generate
from h5_experiment_registry import sha
from h6_registered_strategy_runner import prepare


class SegmentedFamilyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name).resolve()
        cls.entries = []
        for i in range(3):
            raw = cls.root / f"raw{i}"
            dataset = cls.root / f"dataset{i}"
            pin, *_ = generate(
                raw, 2_000_000, levels=8, start_ms=BASE + i * 86400000
            )
            convert(raw, pin, dataset, fixture=True)
            cls.entries.append({
                "dataset_path": str(dataset),
                "dataset_receipt_sha256": hashlib.sha256(
                    (dataset / "dataset.json").read_bytes()
                ).hexdigest(),
                "role": "DEVELOPMENT",
            })
        cls.trials = [
            {"product": "BTC-USD", "hold_ms": 5000},
            {"product": "BTC-USD", "hold_ms": 10000},
        ]
        plan, _ = prepare(cls.entries, 5000, cls.trials, 42, fixture=True)
        cls.pin = sha(plan)
        cls.journal = cls.root / "study.db"
        cls.result = run_study(
            cls.entries, cls.trials, 5000, 42, cls.journal, cls.pin, fixture=True
        )

    def test_real_replay_keeps_gaps_and_all_trials(self):
        out = self.result["diagnostic"]
        self.assertEqual(out["session_count"], 3)
        self.assertEqual(out["trial_count"], 2)
        self.assertTrue(
            out["all_complete"], self.result["development_report"]["results"]
        )
        self.assertGreater(out["between_session_gap_ms"], 0)
        self.assertEqual(
            out["sum_session_receiver_span_ms"] + out["between_session_gap_ms"],
            out["wall_span_ms"],
        )
        self.assertEqual(out["paired_status"], "DESCRIPTIVE_ONLY")
        self.assertEqual(len(out["trials"][1]["paired_session_deltas"]), 3)
        self.assertFalse(out["equity_stitched"])
        self.assertIsNone(out["dsr"])
        self.assertIsNone(out["pbo"])
        self.assertIsNone(out["annualized_sharpe"])
        self.assertFalse(out["research_admitted"])

    def test_wrong_plan_rejected_before_journal(self):
        path = self.root / "rejected.db"
        with self.assertRaisesRegex(ValueError, "PREEXECUTION_PLAN_PIN"):
            run_study(
                self.entries, self.trials, 5000, 42, path, "0" * 64, fixture=True
            )
        self.assertFalse(path.exists())

    def test_omitting_trial_does_not_pass_even_with_new_report_hash(self):
        report = copy.deepcopy(self.result["development_report"])
        report["results"].pop()
        with self.assertRaisesRegex(ValueError, "H8_INVENTORY"):
            analyze(report, self.journal, self.pin, report["registry_head_sha256"],
                    sha(report))

    def test_result_mutation_rejected(self):
        report = copy.deepcopy(self.result["development_report"])
        report["results"][0]["sessions"][0]["net_return"] = .1
        with self.assertRaisesRegex(ValueError, "H8_RESULT_PIN"):
            analyze(report, self.journal, self.pin, report["registry_head_sha256"],
                    sha(report))

    def test_external_report_pin_required(self):
        report = self.result["development_report"]
        with self.assertRaisesRegex(ValueError, "H8_REPORT_PIN"):
            analyze(report, self.journal, self.pin, report["registry_head_sha256"],
                    "0" * 64)

    def test_holdout_not_accessed(self):
        entries = copy.deepcopy(self.entries)
        entries[-1]["role"] = "DECLARED_HOLDOUT"
        entries[-1]["dataset_path"] = "/nonexistent/holdout"
        with self.assertRaisesRegex(ValueError, "H6_DEVELOPMENT_ONLY"):
            run_study(
                entries, self.trials, 5000, 42, self.root / "holdout.db",
                self.pin, fixture=True,
            )

    def test_original_short_fixture_remains_failed_not_imputed(self):
        raw = self.root / "short_raw"
        dataset = self.root / "short_dataset"
        pin, *_ = generate(raw, 200000, levels=8, start_ms=BASE)
        convert(raw, pin, dataset, fixture=True)
        entry = {
            "dataset_path": str(dataset),
            "dataset_receipt_sha256": hashlib.sha256(
                (dataset / "dataset.json").read_bytes()
            ).hexdigest(),
            "role": "DEVELOPMENT",
        }
        plan, _ = prepare([entry], 0, self.trials, 42, fixture=True)
        result = run_study(
            [entry], self.trials, 0, 42, self.root / "short.db", sha(plan),
            fixture=True,
        )
        out = result["diagnostic"]
        self.assertFalse(out["all_complete"])
        self.assertEqual(out["paired_status"], "INCOMPLETE_TRIAL_FAMILY")
        for row in out["trials"]:
            self.assertEqual(row["status"], "FAILED")
            self.assertEqual(row["failure_reason"], "INCOMPLETE_SESSION")
            self.assertIsNone(row["paired_session_deltas"])
            self.assertIsNone(row["equal_session_mean_net_return"])

    def test_inner_h6_plan_guard_before_creation(self):
        from h6_registered_strategy_runner import run

        path = self.root / "inner_rejected.db"
        with self.assertRaisesRegex(ValueError, "H6_EXPECTED_PLAN_PIN"):
            run(
                self.entries, 5000, self.trials, 42, path,
                fixture=True, expected_plan_sha256="0" * 64,
            )
        self.assertFalse(path.exists())
