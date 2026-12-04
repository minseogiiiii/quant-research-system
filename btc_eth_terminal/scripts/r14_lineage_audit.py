"""Read-only R14-to-H5 boundary audit. Never import, rerun or admit a legacy trial."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sqlite3
import tempfile
import zipfile
from collections import Counter
from contextlib import closing
from pathlib import Path, PurePosixPath

from h5_experiment_registry import ZERO, hex64
from independent_soak_replay import strict_json

ROOT = "research_registry/"
MAX_ARCHIVE = 16 * 1024**2
MAX_MEMBER = 12 * 1024**2
MAX_TOTAL = 64 * 1024**2
MAX_MEMBERS = 1_000
MAX_EVENTS = 2_000


def require(ok, why):
    if not ok:
        raise ValueError("R14_" + why)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def path_ok(name):
    if type(name) is not str or "\\" in name:
        return False
    path = PurePosixPath(name)
    return (
        bool(path.parts)
        and not path.is_absolute()
        and all(part not in ("", ".", "..") for part in name.split("/"))
    )


def inventory(z):
    rows = [i for i in z.infolist() if not i.is_dir()]
    names = {i.filename for i in rows}
    require(
        0 < len(rows) <= MAX_MEMBERS
        and len(names) == len(rows)
        and all(path_ok(i.filename) and i.file_size <= MAX_MEMBER for i in rows)
        and sum(i.file_size for i in rows) <= MAX_TOTAL,
        "ARCHIVE_INVENTORY",
    )
    return names


def member(z, names, path, pin):
    require(path_ok(path) and path in names and hex64(pin), "REFERENCE")
    raw = z.read(path)
    require(digest(raw) == pin, "REFERENCE_HASH")
    return raw


def legacy_event_hash(seq, ts, kind, row, prev):
    # Unlike H5 canonical JSON, R14 keeps non-ASCII characters in UTF-8.
    return digest(
        json.dumps(
            [seq, ts, kind, row, prev],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    )


def event_rows(db, head):
    require(db.execute("PRAGMA integrity_check").fetchone() == ("ok",), "SQLITE")
    tables = db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()
    require(tables == [("events",)], "LEGACY_SCHEMA")
    previous = ZERO
    for step, (seq, ts, kind, payload, prev, digest_) in enumerate(
        db.execute("SELECT seq,ts,kind,payload,prev,digest FROM events ORDER BY seq"), 1
    ):
        row = strict_json(payload)
        require(
            step == seq <= MAX_EVENTS
            and prev == previous
            and digest_ == legacy_event_hash(seq, ts, kind, row, prev),
            "EVENT_CHAIN",
        )
        require(
            type(row) is dict and type(row.get("id")) is str and bool(row["id"]),
            "EVENT_ID",
        )
        previous = digest_
        yield kind, row
    require(previous != ZERO and previous == head, "HEAD")


def audit(archive, archive_sha, sqlite_sha, legacy_head):
    archive = Path(archive)
    require(
        archive.is_file()
        and not archive.is_symlink()
        and all(hex64(x) for x in (archive_sha, sqlite_sha, legacy_head)),
        "PINS",
    )
    with archive.open("rb") as f:
        raw = f.read(MAX_ARCHIVE + 1)
    require(0 < len(raw) <= MAX_ARCHIVE and digest(raw) == archive_sha, "ARCHIVE_PIN")
    seen = {"hypothesis": set(), "dataset": set(), "experiment": set()}
    plans, starts, running = {}, {}, Counter()
    terminals, ended = set(), set()
    counts, links, outcomes = Counter(), Counter(), Counter()

    def check(z, names, key, path, pin):
        result = member(z, names, path, pin)
        links[key] += 1
        return result

    with zipfile.ZipFile(io.BytesIO(raw)) as outer, tempfile.TemporaryDirectory() as td:
        names = inventory(outer)
        db_path = Path(td).resolve() / "legacy.sqlite3"
        db_path.write_bytes(member(outer, names, ROOT + "registry.sqlite3", sqlite_sha))
        with closing(
            sqlite3.connect(
                db_path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=0.25
            )
        ) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 32768)
            for kind, row in event_rows(db, legacy_head):
                counts[kind] += 1
                ident = row["id"]
                for key, target in (
                    ("hypothesis_ids", "hypothesis"),
                    ("dataset_ids", "dataset"),
                    ("primary_dataset_ids", "dataset"),
                    ("parents", "experiment"),
                ):
                    if key in row:
                        refs = row[key]
                        require(
                            type(refs) is list
                            and all(type(x) is str and x in seen[target] for x in refs),
                            "DEPENDENCY_ORDER",
                        )
                        links["earlier_dependencies"] += len(refs)
                if kind in ("hypothesis", "dataset"):
                    seen[kind].add(ident)
                elif kind in ("plan", "historical_import"):
                    require(ident not in seen["experiment"], "EXPERIMENT_DUPLICATE")
                    if kind == "plan" or "protocol_file" in row:
                        check(
                            outer,
                            names,
                            "protocol",
                            ROOT + row["protocol_file"],
                            row["protocol_sha256"],
                        )
                    if kind == "plan":
                        check(
                            outer,
                            names,
                            "analysis_source_record",
                            ROOT + row["analysis_code_file"],
                            row["analysis_code_sha256"],
                        )
                        plans[ident] = (
                            row["protocol_sha256"],
                            row["analysis_code_sha256"],
                        )
                    seen["experiment"].add(ident)
                elif kind == "run_start":
                    require(
                        ident not in starts
                        and row["experiment_id"] in plans
                        and row["experiment_id"] not in terminals,
                        "RUN_START",
                    )
                    starts[ident] = (row["log_file"], row["experiment_id"])
                    running[row["experiment_id"]] += 1
                elif kind == "run_end":
                    require(ident in starts and ident not in ended, "RUN_END")
                    require(type(row["exit_code"]) is int, "EXIT_CODE")
                    outcomes["zero" if row["exit_code"] == 0 else "nonzero"] += 1
                    log, experiment = starts[ident]
                    check(outer, names, "run_log", ROOT + log, row["log_sha256"])
                    running[experiment] -= 1
                    ended.add(ident)
                elif kind in ("fail", "complete"):
                    require(
                        ident in plans
                        and ident not in terminals
                        and not running[ident],
                        "TERMINAL",
                    )
                    require(
                        plans[ident]
                        == (row["protocol_sha256"], row["analysis_code_sha256"]),
                        "PRECOMMIT_DRIFT",
                    )
                    terminals.add(ident)
                elif kind == "negative":
                    require(row["experiment_id"] in seen["experiment"], "NEGATIVE_LINK")
                    links["earlier_dependencies"] += 1
                else:
                    require(kind == "roadmap", "EVENT_KIND")

                if kind in ("historical_import", "complete"):
                    package = row["package"]
                    declared = package["audit"]
                    filename = package["file"]
                    require(path_ok(filename) and "/" not in filename, "PACKAGE_NAME")
                    body = check(
                        outer,
                        names,
                        "package_zip",
                        ROOT + "archives/" + filename,
                        declared["sha256"],
                    )
                    with zipfile.ZipFile(io.BytesIO(body)) as nested:
                        nested_names = inventory(nested)
                        members = declared["members"]
                        require(
                            type(members) is dict
                            and 0
                            < len(members)
                            == declared["verified_members"]
                            <= MAX_MEMBERS,
                            "PACKAGE_MEMBERS",
                        )
                        for name, value in members.items():
                            check(
                                nested,
                                nested_names,
                                "declared_package_member",
                                name,
                                value,
                            )

    require(starts.keys() == ended and plans.keys() == terminals, "UNFINISHED")
    return {
        "schema": "r14_legacy_lineage_audit_v1",
        "event_counts": dict(counts),
        "links_checked": dict(links),
        "run_exit_counts": dict(outcomes),
        "registry_compatibility": "LEGACY_EVENTS_NOT_H5_PLAN_JOURNAL",
        "admitted_h5_trials": 0,
        "dataset_source_bytes_independently_reverified": False,
        "archived_code_executed": False,
        "external_provenance_verified": False,
        "oos_approved": False,
        "orders_enabled": False,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive", type=Path)
    p.add_argument("--archive-sha", required=True)
    p.add_argument("--sqlite-sha", required=True)
    p.add_argument("--head", required=True)
    a = p.parse_args()
    print(
        json.dumps(
            audit(a.archive, a.archive_sha, a.sqlite_sha, a.head),
            sort_keys=True,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
