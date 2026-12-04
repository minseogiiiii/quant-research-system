"""Local synthetic R14-shaped journal; never contains historical data."""

import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path

from h5_experiment_registry import ZERO
from r14_lineage_audit import ROOT, audit, digest, legacy_event_hash


class LegacyAuditTests(unittest.TestCase):
    def bundle(self, temp, *, parent=None, drift=False, payload=b"summary", tail=True):
        root = Path(temp)
        dbfile = root / "registry.sqlite3"
        protocol, code, log = b"protocol", b"frozen code", b"run log"
        with io.BytesIO() as io_file:
            with zipfile.ZipFile(io_file, "w") as inner:
                inner.writestr("summary.json", payload)
            package = io_file.getvalue()
        pins = {
            "protocol_sha256": digest(protocol),
            "analysis_code_sha256": digest(code),
        }
        events = [
            ("hypothesis", {"id": "한글"}),
            ("dataset", {"id": "D"}),
            (
                "plan",
                {
                    "id": "E",
                    "hypothesis_ids": ["한글"],
                    "dataset_ids": ["D"],
                    "parents": [] if parent is None else [parent],
                    "protocol_file": "spec.md",
                    "analysis_code_file": "code.txt",
                    **pins,
                },
            ),
            ("run_start", {"id": "R", "experiment_id": "E", "log_file": "logs/R.log"}),
            ("run_end", {"id": "R", "exit_code": 1, "log_sha256": digest(log)}),
        ]
        if tail:
            events.append(
                (
                    "complete",
                    {
                        "id": "E",
                        **pins,
                        "package": {
                            "file": "pkg.zip",
                            "audit": {
                                "sha256": digest(package),
                                "verified_members": 1,
                                "members": {"summary.json": digest(b"summary")},
                            },
                        },
                    },
                )
            )
            if drift:
                events[-1][1]["protocol_sha256"] = "a" * 64
        with closing(sqlite3.connect(dbfile)) as db:
            db.execute("CREATE TABLE events (seq, ts, kind, payload, prev, digest)")
            prev = ZERO
            for i, (name, row) in enumerate(events, 1):
                head = legacy_event_hash(i, "clock", name, row, prev)
                db.execute(
                    "INSERT INTO events VALUES (?,?,?,?,?,?)",
                    (i, "clock", name, json.dumps(row), prev, head),
                )
                prev = head
            db.commit()
        outer = root / "fixture.zip"
        dbbytes = dbfile.read_bytes()
        with zipfile.ZipFile(outer, "w") as z:
            z.writestr(ROOT + "registry.sqlite3", dbbytes)
            z.writestr(ROOT + "spec.md", protocol)
            z.writestr(ROOT + "code.txt", code)
            z.writestr(ROOT + "logs/R.log", log)
            z.writestr(ROOT + "archives/pkg.zip", package)
        return outer, digest(outer.read_bytes()), digest(dbbytes), head

    def test_marks_legacy_complete_nonzero_run_without_h5_admission(self):
        with tempfile.TemporaryDirectory() as temp:
            args = self.bundle(temp)
            result = audit(*args)
            self.assertEqual(result["event_counts"]["complete"], 1)
            self.assertEqual(result["links_checked"]["declared_package_member"], 1)
            self.assertEqual(result["run_exit_counts"], {"nonzero": 1})
            self.assertEqual(
                result["registry_compatibility"], "LEGACY_EVENTS_NOT_H5_PLAN_JOURNAL"
            )
            self.assertEqual(result["admitted_h5_trials"], 0)
            self.assertFalse(result["oos_approved"])
            self.assertFalse(result["archived_code_executed"])
            self.assertEqual(digest(args[0].read_bytes()), args[1])

    def test_rejects_nonmatching_pins(self):
        for idx, why in ((1, "ARCHIVE_PIN"), (2, "REFERENCE_HASH"), (3, "HEAD")):
            with self.subTest(idx=idx), tempfile.TemporaryDirectory() as temp:
                args = list(self.bundle(temp))
                args[idx] = "f" * 64
                with self.assertRaisesRegex(ValueError, why):
                    audit(*args)

    def test_rejects_even_rehashed_bad_lineage(self):
        for kwargs, why in (
            ({"parent": "future"}, "DEPENDENCY_ORDER"),
            ({"drift": True}, "PRECOMMIT_DRIFT"),
            ({"payload": b"changed nested member"}, "REFERENCE_HASH"),
            ({"tail": False}, "UNFINISHED"),
        ):
            with (
                self.subTest(why=why),
                tempfile.TemporaryDirectory() as temp,
                self.assertRaisesRegex(ValueError, why),
            ):
                audit(*self.bundle(temp, **kwargs))
