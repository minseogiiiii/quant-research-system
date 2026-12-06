"""Audit one reviewed offline ZIP. No network, authorization, or launcher.

Metadata inputs must come from a trusted GitHub API lookup by the caller.
An evidence summary is not a signature, permission, or readiness attestation.
"""

import argparse
import hashlib
import io
import json
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path

HEAD = "39231a278652df2b0d0bb601c49c4d0048521ada"
BRANCH = "development/p0d10-duplicate-diagnostic-20261206"
REPO_ID = 1307042019
RUN = 47624869379
JOB = 146003943926
ARTIFACT = 15977081660
WORKFLOW = 442679237
ZIP_SIZE = 2636
DIGEST = "126f3be32621f440bdb1d6ae08adbe8e6cc0d83a0fa0d1a44a20df15069afd93"
EXPIRY = "2026-12-20T07:51:34Z"

# Exact observed witnesses for this run, not thresholds for future runs.
WITNESSES = {
    "D32_NATIVE_DRY": {
        "armed": False,
        "capture_messages": 0,
        "first_scope_consumed": False,
        "manifest_sha256": (
            "e1406be791a5820e434812b3ded77cb3432389511572ddb2bb2f9708710b9189"
        ),
        "market_observation_verified": False,
        "mode": "preconnect-only",
        "orders_enabled": False,
        "qualification_verified": False,
        "ready_clock_started": False,
        "session_empty_after_wait": True,
    },
    "D32_REAL_CLOCK_LOOPBACK": {
        "accepted_messages": 26,
        "archive_line_bytes": 10836,
        "child_reaped": True,
        "first_fault": "D32_DISK_FENCE",
        "market_observation_verified": False,
        "min_free_bytes": 94367461376,
        "peak_rss_bytes": 64225280,
        "queue_peak_records": 1,
        "ready_span_ns": 2190543198,
        "synthetic": True,
    },
    "D32_BYTE_STRESS": {
        "synthetic": True,
        "archived_bytes": 500000000,
        "sealed_messages": 56,
        "frame_bytes": 9000000,
        "queue_peak": 1,
        "elapsed_ms": 7828,
        "writer_reaped": True,
        "market_observation_verified": False,
    },
}


class EvidenceRejected(ValueError):
    """No offline proof can be reported for the supplied inputs."""


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise EvidenceRejected(f"duplicate JSON field: {key}")
        result[key] = value
    return result


def _nonfinite(value):
    raise EvidenceRejected(f"non-finite JSON constant: {value}")


def _decode(value):
    return json.loads(value, object_pairs_hook=_object, parse_constant=_nonfinite)


def _exact_subset(actual, expected, label):
    # bool and int compare equal with ordinary Python equality.
    if not isinstance(actual, dict) or any(
        key not in actual
        or type(actual[key]) is not type(value)
        or actual[key] != value
        for key, value in expected.items()
    ):
        raise EvidenceRejected(f"wrong {label}")


def _verify_metadata(run, job, artifact, now):
    _exact_subset(
        run,
        {
            "id": RUN,
            "head_sha": HEAD,
            "head_branch": BRANCH,
            "workflow_id": WORKFLOW,
            "run_attempt": 1,
            "status": "completed",
            "conclusion": "success",
            "event": "push",
        },
        "first push run",
    )
    _exact_subset(run.get("repository"), {"id": REPO_ID}, "run repository")
    _exact_subset(
        job,
        {
            "id": JOB,
            "run_id": RUN,
            "head_sha": HEAD,
            "run_attempt": 1,
            "name": "preflight-only",
            "status": "completed",
            "conclusion": "success",
        },
        "first-attempt job",
    )
    _exact_subset(
        artifact,
        {
            "id": ARTIFACT,
            "name": "d32-preflight-evidence",
            "size_in_bytes": ZIP_SIZE,
            "expired": False,
            "expires_at": EXPIRY,
            "digest": f"sha256:{DIGEST}",
        },
        "artifact receipt",
    )
    _exact_subset(
        artifact.get("workflow_run"),
        {
            "id": RUN,
            "repository_id": REPO_ID,
            "head_repository_id": REPO_ID,
            "head_branch": BRANCH,
            "head_sha": HEAD,
        },
        "artifact source",
    )
    if now.utcoffset() is None or not (
        datetime.fromisoformat("2026-12-06T07:51:35Z")
        <= now
        < datetime.fromisoformat(EXPIRY)
    ):
        raise EvidenceRejected("artifact outside verified availability window")


def _read_zip(raw):
    if len(raw) != ZIP_SIZE or hashlib.sha256(raw).hexdigest() != DIGEST:
        raise EvidenceRejected("ZIP size or digest mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        if sorted(member.filename for member in members) != ["ruff.txt", "tests.txt"]:
            raise EvidenceRejected("wrong ZIP inventory")
        if any(not 0 < member.file_size <= 65_536 for member in members):
            raise EvidenceRejected("ZIP member over budget or empty")
        if archive.testzip() is not None:
            raise EvidenceRejected("ZIP CRC mismatch")
        return tuple(
            archive.read(name).decode("utf-8") for name in ("ruff.txt", "tests.txt")
        )


def _verify_logs(ruff, tests):
    if ruff != "All checks passed!\n":
        raise EvidenceRejected("Ruff success missing")
    lines = tests.splitlines()
    for marker, expected in WITNESSES.items():
        matches = [line for line in lines if marker in line]
        if len(matches) != 1:
            raise EvidenceRejected(f"missing or duplicate {marker}")
        prefix, separator, payload = matches[0].partition(f"{marker} ")
        valid_prefix = (
            prefix == "# "
            if marker == "D32_BYTE_STRESS"
            else re.fullmatch(
                r"test_\w+ \(test_p0d32_\w+\.\w+\.test_\w+\) \.\.\. ", prefix
            )
        )
        if not separator or not valid_prefix:
            raise EvidenceRejected(f"invalid framing for {marker}")
        decoded = _decode(payload)
        _exact_subset(decoded, expected, marker)
        if decoded.keys() != expected.keys():
            raise EvidenceRejected(f"unexpected fields for {marker}")
    python_counts = [line for line in lines if line.startswith("Ran ")]
    if len(python_counts) != 1 or not re.fullmatch(
        r"Ran 25 tests in \d+\.\d+s", python_counts[0]
    ):
        raise EvidenceRejected("wrong Python test count")
    if lines.count("OK") != 1:
        raise EvidenceRejected("Python pass missing")
    for key, count in {
        "tests": 17,
        "pass": 17,
        "fail": 0,
        "cancelled": 0,
        "skipped": 0,
        "todo": 0,
    }.items():
        if [line for line in lines if line.startswith(f"# {key} ")] != [
            f"# {key} {count}"
        ]:
            raise EvidenceRejected(f"wrong Node {key} count")


def verify_offline_evidence(run, job, artifact, raw, *, now):
    _verify_metadata(run, job, artifact, now)
    _verify_logs(*_read_zip(raw))
    return {
        "reviewed_head": HEAD,
        "preflight": {
            "run": RUN,
            "attempt": 1,
            "job": JOB,
            "artifact": ARTIFACT,
            "sha256": DIGEST,
        },
        "caps": {
            "parent_seconds": 1920,
            "fence_seconds": 1890,
            "exclusive_setup_seconds": 45,
            "target_ready_seconds": 1800,
            "raw_and_encoded_bytes_each": 500_000_000,
            "records": 200_000,
            "encoded_frame_bytes": 9_000_000,
            "producer_rss_bytes": 536_870_912,
            "initial_free_bytes": 6_988_709_120,
            "reserve_free_bytes": 4_294_967_296,
        },
        "offline_artifact_verified": True,
        "market_capture_authorized": False,
        "execution_ready": False,
    }


def _bounded_file(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise EvidenceRejected("input exceeds size limit")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run", "job", "artifact", "zip"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    try:
        run, job, artifact = (
            _decode(_bounded_file(path, 262_144))
            for path in (args.run, args.job, args.artifact)
        )
        result = verify_offline_evidence(
            run, job, artifact, _bounded_file(args.zip, ZIP_SIZE), now=datetime.now(UTC)
        )
    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile) as exc:
        parser.exit(2, f"Offline evidence rejected: {exc}\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
