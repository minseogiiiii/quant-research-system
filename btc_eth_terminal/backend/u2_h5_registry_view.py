"""Read-only H5 metadata projection; never a research or execution approval."""
from __future__ import annotations

import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from h5_experiment_registry import MAX_DOCUMENT, hex64, inspect_db

MAX_JOURNAL_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True)
class RegistryView:
    """Operator-selected sealed local journal, externally supplied plan/head pins."""

    path: Path
    plan_sha256: str
    head_sha256: str

    def read(self) -> dict:
        path = self.path
        if (
            not path.is_absolute()
            or any(p.is_symlink() for p in (path, *path.parents))
            or not path.is_file()
            or not 0 < path.stat().st_size <= MAX_JOURNAL_BYTES
            or not hex64(self.plan_sha256)
            or not hex64(self.head_sha256)
            or any(
                Path(str(path) + suffix).exists()
                for suffix in ("-journal", "-wal", "-shm")
            )
        ):
            raise ValueError("U2_JOURNAL_NOT_SEALED_OR_BOUNDED")
        # Local trusted operator supplies the path and independent pins, not HTTP.
        # Do not call H5's read/write connect() from this read-only adapter.
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.25)
        ) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_DOCUMENT + 4096)
            db.execute("BEGIN")
            if db.execute("PRAGMA journal_mode").fetchone() != ("delete",):
                raise ValueError("U2_JOURNAL_MODE")
            if db.execute(
                "SELECT type FROM sqlite_schema WHERE name='journal'"
            ).fetchone() != ("table",):
                raise ValueError("U2_JOURNAL_SCHEMA")
            result = inspect_db(db, self.plan_sha256)
            if result["head_sha256"] != self.head_sha256:
                raise ValueError("U2_HEAD_MISMATCH")
        plan = result["plan"]
        counts = Counter(result["state"].values())
        trials = []
        for trial in plan["trials"]:
            tid = trial["trial_id"]
            row = {"trial_id": tid, "status": result["state"][tid]}
            outcome = result["results"].get(tid, {})
            if row["status"] == "COMPLETE":
                row.update(
                    return_series_sha256=outcome["return_series_sha256"],
                    result_sha256=outcome["result_sha256"],
                )
            elif row["status"] == "FAILED":
                row["failure_code"] = outcome["reason"]
            trials.append(row)
        return {
            "schema": "u2_h5_registry_view_v1",
            "source_kind": plan["source_kind"],
            "plan_sha256": result["plan_sha256"],
            "head_sha256": result["head_sha256"],
            "event_count": result["event_count"],
            "lineage": {
                key: plan[key]
                for key in (
                    "dataset_catalog_sha256",
                    "strategy_code_sha256",
                    "cost_policy_sha256",
                    "split_policy_sha256",
                )
            },
            "trial_counts": {
                state: counts[state]
                for state in ("PLANNED", "RUNNING", "COMPLETE", "FAILED")
            },
            "trials": trials,
            "all_terminal": result["all_terminal"],
            "all_complete": result["all_complete"],
            "journal_chain_verified": True,
            "result_payloads_verified": False,
            "historical_r14_imported": False,
            "research_admitted": False,
            "executable_alpha_verified": False,
            "orders_enabled": False,
        }
