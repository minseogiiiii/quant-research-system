import copy
import json
import math
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from paper_strategy_gate import Bar, paper, position, pulse, qualify, read_bars

TS = 1_700_000_000
COSTS = (12.0, 2.0, 3.0)


def series(n=480):
    prices = [100 + 8 * math.sin(i * math.pi / 10) for i in range(n + 1)]
    return [Bar(TS + i * 60, "BTC-USD", prices[i], prices[i + 1]) for i in range(n)]


class StrategyGateTest(unittest.TestCase):
    def test_folds_and_positive_path(self):
        bars = series()
        report = qualify(bars[:400], 60, *COSTS)
        self.assertEqual(report["verdict"], "PAPER_ELIGIBLE")
        self.assertEqual(len(report["holdout_folds"]), 2)
        self.assertLess(report["train_end_ts"], report["holdout_folds"][0]["from_ts"])
        self.assertLess(
            report["holdout_folds"][0]["thru_ts"], report["holdout_folds"][1]["from_ts"]
        )
        with tempfile.TemporaryDirectory() as work:
            db = Path(work, "paper.db")
            self.assertEqual(paper(bars[:400], report, db)["new_fills"], 0)
            first = paper(bars[:440], report, db)
            self.assertGreater(first["new_fills"], 0)
            self.assertFalse(first["real_orders_enabled"])
            self.assertEqual(paper(bars[:440], report, db)["new_fills"], 0)
            second = paper(bars, report, db)
            self.assertGreater(second["new_fills"], 0)
            with sqlite3.connect(db) as conn:
                count, earliest = conn.execute(
                    "SELECT count(*), min(ts) FROM fills"
                ).fetchone()
            self.assertEqual(count, first["new_fills"] + second["new_fills"])
            self.assertGreater(earliest, report["through_ts"])
            changed = list(bars)
            changed[422] = replace(changed[422], close=999)
            with self.assertRaisesRegex(ValueError, "PAPER_HISTORY_CHANGED"):
                paper(changed, report, db)

    def test_holdout_cannot_change_training_selection(self):
        bars = series()
        report = qualify(bars, 60, *COSTS)
        revised = bars[:240] + [replace(b, open=100, close=100) for b in bars[240:]]
        neg = qualify(revised, 60, *COSTS)
        self.assertEqual(report["window"], neg["window"])
        self.assertEqual(
            report["training_at_double_cost"], neg["training_at_double_cost"]
        )
        self.assertEqual(neg["verdict"], "REJECTED")

    def test_signal_never_uses_execution_bar_close(self):
        bars = series()
        for i in range(13, 24):
            left, right = position(), position()
            modified = list(bars)
            modified[i] = replace(modified[i], close=1000)
            a = pulse(bars, i, 3, left, 0.005)
            b = pulse(modified, i, 3, right, 0.005)
            self.assertEqual(left["units"], right["units"])
            self.assertEqual(left["cash"], right["cash"])
            self.assertEqual(bool(a), bool(b))

    def test_drawdown_stops_entries_and_liquidates_at_next_open(self):
        bars = series()
        s = position()
        k = 21
        self.assertEqual(pulse(bars, k, 3, s, 0.005)["side"], "BUY")
        bars[k + 1] = replace(bars[k + 1], close=40)
        pulse(bars, k + 1, 3, s, 0.005)
        self.assertTrue(s["halted"])
        self.assertEqual(pulse(bars, k + 2, 3, s, 0.005)["side"], "SELL")
        for i in range(k + 3, k + 12):
            self.assertIsNone(pulse(bars, i, 3, s, 0.005))
        self.assertEqual(s["units"], 0)

    def test_forged_qualification_rejected(self):
        bars = series()
        report = qualify(bars[:400], 60, *COSTS)
        bad = copy.deepcopy(report)
        bad["window"] = 999
        with tempfile.TemporaryDirectory() as work:
            db = Path(work, "never.db")
            with self.assertRaisesRegex(ValueError, "QUALIFICATION_MISMATCH"):
                paper(bars, bad, db)
            self.assertFalse(db.exists())

    def test_cli_qualification_then_paper_and_stop(self):
        script = str(Path(__file__).with_name("paper_strategy_gate.py"))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            input_csv, report, db, stop = (
                root / name for name in ("bars.csv", "gate.json", "paper.db", "STOP")
            )
            bars = series()

            def write_bars(count):
                input_csv.write_text(
                    "ts,product,open,close\n"
                    + "".join(
                        f"{b.ts},{b.product},{b.open},{b.close}\n" for b in bars[:count]
                    )
                )

            write_bars(400)
            qualify_cmd = [
                sys.executable,
                script,
                "qualify",
                str(input_csv),
                "--bar-seconds",
                "60",
                "--fee-bps",
                "12",
                "--spread-bps",
                "2",
                "--slip-bps",
                "3",
            ]
            result = subprocess.run(
                qualify_cmd, text=True, capture_output=True, check=True
            )
            report.write_text(result.stdout)
            write_bars(480)
            cmd = [
                sys.executable,
                script,
                "paper",
                str(input_csv),
                str(report),
                str(db),
            ]
            result = subprocess.run(cmd, text=True, capture_output=True, check=True)
            self.assertGreater(json.loads(result.stdout)["new_fills"], 0)
            stop.touch()
            result = subprocess.run(
                cmd + ["--stop-file", str(stop)],
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertEqual(json.loads(result.stdout)["status"], "MANUAL_STOP")

    def test_bad_input_and_no_live_command(self):
        bad = (
            "1,BTC-USD,100,NaN\n",
            "1,BTC-USD,100,100\n1,BTC-USD,100,100\n",
            "1,BTC-USD,100,100\n121,BTC-USD,100,100\n",
            "1,BTC-USD,100,100\n61,ETH-USD,100,100\n",
        )
        with tempfile.TemporaryDirectory() as work:
            file = Path(work, "bad.csv")
            for rows in bad:
                file.write_text("ts,product,open,close\n" + rows)
                with self.assertRaises(ValueError):
                    read_bars(file, 60)
        cli = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).with_name("paper_strategy_gate.py")),
                "live",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(cli.returncode, 0)
        self.assertIn("invalid choice", cli.stderr)
