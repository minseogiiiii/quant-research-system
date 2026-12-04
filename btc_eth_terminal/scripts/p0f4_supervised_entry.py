"""One explicitly scoped public read-only attempt; no dispatcher or CLI defaults."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import time
from pathlib import Path

from p0e4_quarantine_audit import MAX_MANIFEST, pinned
from p0f4_failure_diagnostics import EntryFailure
from p0f4_launch_dry_run import launch_dry_run
from p0f4_offline_policy import PRODUCTS, need
from p0f4_one_shot import Envelope, Reservation, verify_reservation
from p0f4_receiver_scope import reserve_receiver_scope
from p0f4_segmented_fixture import SegmentedTap
from p0f4_supervised_audit import assess_supervised_30m
from p0f4_supervised_gateway import SupervisedGateway
from p0f4_supervisor import receiver_env, supervise_started_receiver

GATEWAY_ARTIFACT = 15871411325
GATEWAY_RUN = 47392288601
GATEWAY_SOURCE = "3e5101fbe8e7bd3c3f50a5ca90c3b9f2a8adc5d2"
GATEWAY_ZIP_SHA = "e24a08f67b75a0f2239dcc8ac951cc4b3599ca78cf7e620edb860ae962cdd763"
CODE_SUFFIX = {".py", ".js", ".mjs", ".json"}
RUNTIME_DIRS = ("btc_eth_terminal/backend", "btc_eth_terminal/scripts")
COLLECTOR_REL = "btc_eth_terminal/scripts/p0e_quarantine_collector.mjs"


def read_regular(path, maximum):
    need(path.resolve(strict=True) == path, "ENTRY_SOURCE_PATH")
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as f:
        need(stat.S_ISREG(os.fstat(f.fileno()).st_mode), "ENTRY_REGULAR_FILE")
        raw = f.read(maximum + 1)
    need(len(raw) <= maximum, "ENTRY_FILE_BOUND")
    return raw


def verify_checkout(repo, expected_head):
    """Bind every tracked backend/script code file and reject extra code files."""
    repo = Path(repo)
    need(repo.is_absolute() and repo.resolve(strict=True) == repo, "ENTRY_CHECKOUT")
    env = {"PATH": os.environ["PATH"], "GIT_OPTIONAL_LOCKS": "0"}

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, env=env, timeout=12)

    actual = git("rev-parse", "--verify", "HEAD").decode("ascii").strip()
    need(actual == expected_head, "ENTRY_HEAD")
    records = git("ls-tree", "-rz", actual, "--", *RUNTIME_DIRS).split(b"\0")
    code = {}
    for row in filter(None, records):
        info, name = row.split(b"\t", 1)
        rel = Path(name.decode("utf-8"))
        if rel.suffix not in CODE_SUFFIX:
            continue
        mode, object_type, object_id = info.split()
        need(
            mode in (b"100644", b"100755") and object_type == b"blob",
            "ENTRY_GIT_OBJECT",
        )
        raw = read_regular(repo / rel, 16 * 1024**2)
        prefix = f"blob {len(raw)}\0".encode("ascii")
        need(
            hashlib.sha1(prefix + raw, usedforsecurity=False).hexdigest().encode()
            == object_id,
            "ENTRY_TRACKED_BYTES",
        )
        code[rel.as_posix()] = hashlib.sha256(raw).hexdigest()
    present = {
        p.relative_to(repo).as_posix()
        for sub in RUNTIME_DIRS
        for p in (repo / sub).rglob("*")
        if p.suffix in CODE_SUFFIX
    }
    need(set(code) == present and COLLECTOR_REL in code, "ENTRY_CODE_INVENTORY")
    return hashlib.sha256(canonical_json(code)).hexdigest()


def canonical_json(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def build_entry_evidence(repo, target, reference, *, f3_zip, f4_zip, gateway_zip, head):
    from p0f4_fixture_receipt import verify_fixture_zip

    dry = launch_dry_run(reference, target, f3_zip, f4_zip)
    verify_fixture_zip(
        gateway_zip,
        zip_sha=GATEWAY_ZIP_SHA,
        source_sha=GATEWAY_SOURCE,
        run_id=GATEWAY_RUN,
        run_attempt=1,
    )
    evidence = {
        "schema": "p0f4_entry_evidence_v1",
        "head_sha": head,
        "runtime_files_sha256": verify_checkout(repo, head),
        "preflight": dry["preflight"],
        "gateway_fixture_source": GATEWAY_SOURCE,
        "gateway_fixture_zip_sha": GATEWAY_ZIP_SHA,
    }
    return hashlib.sha256(canonical_json(evidence)).hexdigest()


def archive_candidate(work):
    directory = work / "soak_evidence"
    need(directory.resolve(strict=True) == directory, "ENTRY_ARCHIVE_PATH")
    roots = list(directory.iterdir())
    need(len(roots) == 1, "ENTRY_ARCHIVE_COUNT")
    root = roots[0]
    need(
        root.is_dir()
        and not root.is_symlink()
        and root.name.startswith("coinbase_btc_eth_soak_"),
        "ENTRY_ARCHIVE_PATH",
    )
    manifest = root / "manifest.json"
    pin = hashlib.sha256(read_regular(manifest, MAX_MANIFEST)).hexdigest()
    pinned(manifest, MAX_MANIFEST, pin)
    return root, pin


def capture_owned(repo, work, reservation_frame):
    """Private composition stage. Do not call until run_once has verified scope."""
    node = shutil.which("node")
    need(node is not None and Path(node).is_absolute(), "ENTRY_NODE_RUNTIME")
    version = (
        subprocess.check_output(
            [node, "--version"],
            env={"PATH": os.environ["PATH"]},
            timeout=4,
        )
        .decode("ascii")
        .strip()
    )
    major = version.split(".", 1)[0].removeprefix("v")
    need(major.isdecimal() and int(major) >= 22, "ENTRY_NODE_RUNTIME")
    work.mkdir(mode=0o700)
    phase = "private_setup"
    try:
        with (
            SupervisedGateway() as gateway,
            SegmentedTap(transport=gateway, fixture=False) as tap,
        ):
            endpoint = tap.prepare(work)
            read_fd, write_fd = os.pipe()
            try:
                with os.fdopen(write_fd, "wb") as stream:
                    stream.write(reservation_frame)
                launch_env = receiver_env(
                    work, endpoint, read_fd, path=os.environ["PATH"]
                )
                with (work / "receiver-private.log").open("xb") as log:
                    started_ns = time.monotonic_ns()
                    child = subprocess.Popen(
                        [node, str(repo / COLLECTOR_REL)],
                        cwd=work,
                        env=launch_env,
                        stdout=log,
                        stderr=log,
                        pass_fds=(read_fd,),
                        start_new_session=True,
                    )
                    phase = "receiver_monitor"
                    supervisor = supervise_started_receiver(
                        child,
                        work=work,
                        started_ns=started_ns,
                        observer=tap,
                        log=log,
                    )
            finally:
                os.close(read_fd)
            phase = "gateway_final"
            windows = gateway.finish()
            phase = "archive_audit"
            root, pin = archive_candidate(work)
            source = assess_supervised_30m(
                root, pin, supervisor=supervisor, observed=tap.result
            )
            gateway.schedule.reconcile_archive_ready(
                source["coverage"]["native_time_and_bytes"]
            )
            phase = "receipt_final"
            return assemble_receipt(pin, windows, source, supervisor)
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        # The private raw/archive logs may contain payloads. No auto-repeat or
        # automatic publication of either data or failure text.
        raise EntryFailure(phase, exc, work) from exc


def assemble_receipt(pin, windows, source, supervisor):
    need(
        windows["production_window_lease_verified"] is True
        and windows["eof_revocation_verified"] is True
        and windows["windows"] == 7
        and windows["bounded_gateway_lease"]["peers"] == 14
        and set(windows["matched_receipts"]) == PRODUCTS
        and all(v > 0 for v in windows["matched_receipts"].values())
        and source["witness"]["manifest_sha256"] == pin
        and source["witness"]["three_replay_parity"] is True
        and source["observer"]["tap_archive_byte_parity"] is True
        and source["observer"]["tap_book_parity"] is True
        and supervisor["process"]["session_empty_after_wait"] is True,
        "ENTRY_FINAL_WITNESS",
    )
    return {
        "status": "BOUNDED_PUBLIC_OBSERVATION_VERIFIED",
        "manifest_sha256": pin,
        "sealed_stream_sha256": source["observer"]["sealed_stream_sha256"],
        "receiver_ready_span_ns": source["coverage"]["receiver_ready_span_ns"],
        "sealed_messages": source["observer"]["tap"]["messages"],
        "sealed_bytes": source["observer"]["tap"]["bytes"],
        "windows": windows["windows"],
        "matched_states": windows["matched_receipts"],
        "orders_enabled": False,
        "research_admitted": False,
        "five_hour_approved": False,
        "raw_published": False,
    }


def run_once(
    repo, target, reference, *, ledger, approved, observed, f3_zip, f4_zip, gateway_zip
):
    """Trusted dispatcher only. No authority derived from CLI input or dry-run."""
    # Refuse malformed scope before costly host/source verification, then bind
    # the reservation to recomputed, stable evidence and the same checkout.
    need(type(approved) is Reservation and type(observed) is Envelope, "ENTRY_NO_SCOPE")
    verify_reservation(
        approved, observed, approved.runtime_receipt_sha, int(time.time())
    )
    proof = build_entry_evidence(
        Path(repo),
        Path(target),
        reference,
        f3_zip=f3_zip,
        f4_zip=f4_zip,
        gateway_zip=gateway_zip,
        head=observed.head_sha,
    )
    frame = reserve_receiver_scope(
        ledger, approved, observed, runtime_receipt_sha=proof
    )
    return capture_owned(Path(repo), Path(target), frame)
