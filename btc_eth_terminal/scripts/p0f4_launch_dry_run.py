"""Non-arming one-shot launch check for the pinned BTC/ETH candidate."""

from __future__ import annotations

import hashlib
import os
import shutil
import socket
import stat
import struct
import sys
import tempfile
from pathlib import Path

from p0f4_30m_preflight import F4_COMMIT, check_preflight
from p0f4_offline_policy import PolicyRejected, make_plan, need

CANDIDATE_SHA = "a3fc0dd4cf99014f8b08f60523929516fe355ea4"
SOURCE_PINS = {
    "scripts/p0e_quarantine_archive_writer.mjs": (
        "b9496a136b85949eac91040d36bd50d77ada4415cf57dd74b59e6f27591a4531"
    ),
    "scripts/p0e_quarantine_collector.mjs": (
        "5ee1b94b4469397247626545d24d85043451e90eba08fd1aba5428e75527784f"
    ),
    "scripts/p0e_rejected_raw.mjs": (
        "ecc06a74ce0cb48bfb245addfadf8944b6ad72272f09762de38d7311928a9649"
    ),
    "scripts/p0f2_live_observer.py": (
        "f1daa995071f5c2a0734b62259c5434c5de272475b72fd6ab38f56b852baf313"
    ),
    "scripts/p0f4_window_lease.py": (
        "dd4ea19fae6656bac689c7c88c886bb21b632a52a79b89e03f770f35953768f6"
    ),
    "scripts/p0f4_guarded_fixture.py": (
        "e196be9604129a551e36be5b7b36375a20ac25ebde35b34511fdc2f9a2f3ac20"
    ),
    "scripts/p0f4_segmented_fixture.py": (
        "69df9aff945a35734d21ee8a9e59b25d09fa9a1d702b961391ef172e1433c6ac"
    ),
    "scripts/p0f4_process_guard.py": (
        "88d0018b5702f49c3024791d563e7a7fb8d08d23e90a4022987332e0102e3b74"
    ),
    "scripts/p0f_public_180s.py": (
        "84516b049a2c59d50db0d10b3f04fa017422d78823203a93df4b805487b0932a"
    ),
    "backend/v36_live_gateway.py": (
        "40b7562068b22509f74e19a9a9eb2cba7db2253fd543b2c17eaa681475d89b01"
    ),
    "backend/v36_live_engine.py": (
        "be58d4d0c87e9c73b3f0fa636cf38ea29c053621cd4f52ace0d51224160df329"
    ),
}
SOURCE_FILE_MAX = 512 * 1024


def require_source(root):
    root = Path(root)
    need(root.is_absolute() and root.resolve(strict=True) == root, "DRY_SOURCE_ROOT")
    need(F4_COMMIT == CANDIDATE_SHA, "DRY_SOURCE_EVIDENCE")
    for name, pin in SOURCE_PINS.items():
        path = root / name
        need(path.resolve(strict=True) == path, "DRY_SOURCE_PATH")
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            need(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "DRY_SOURCE_FILE")
            raw = stream.read(SOURCE_FILE_MAX + 1)
        need(
            0 < len(raw) <= SOURCE_FILE_MAX and hashlib.sha256(raw).hexdigest() == pin,
            "DRY_SOURCE_PIN",
        )
    return len(SOURCE_PINS)


def unix_peer_probe(parent):
    """Bind an isolated local socket, authenticate our own peer, then remove it."""
    with tempfile.TemporaryDirectory(prefix="f4-ipc-", dir=parent) as work:
        endpoint = Path(work) / "p"
        need(len(os.fsencode(endpoint)) <= 100, "DRY_IPC_PATH")
        with (
            socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server,
            socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client,
        ):
            server.settimeout(1)
            client.settimeout(1)
            server.bind(str(endpoint))
            endpoint.chmod(0o600)
            server.listen(1)
            client.connect(str(endpoint))
            conn, _ = server.accept()
            with conn:
                peer = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                pid, uid, _ = struct.unpack("3i", peer)
                need((pid, uid) == (os.getpid(), os.getuid()), "DRY_IPC_PEER")


def qualify_host(target):
    target = Path(target)
    parent = target.parent
    need(
        sys.platform.startswith("linux")
        and Path("/proc/self/stat").is_file()
        and hasattr(socket, "SO_PEERCRED"),
        "DRY_LINUX_HOST",
    )
    need(
        target.is_absolute()
        and parent.resolve(strict=True) == parent
        and parent.is_dir()
        and not os.path.lexists(target),
        "DRY_WORK_TARGET",
    )
    need(len(os.fsencode(target / "tap.sock")) <= 100, "DRY_IPC_PATH")
    free = shutil.disk_usage(parent).free
    make_plan(free)
    try:
        unix_peer_probe(parent)
    except OSError as exc:
        raise PolicyRejected("P0F4_DRY_IPC_UNAVAILABLE") from exc
    return {"linux_local_peer_verified": True, "disk_free_bytes": free}


def launch_dry_run(source_root, target, f3_zip, f4_zip):
    count = require_source(source_root)
    host = qualify_host(target)
    evidence = check_preflight(f3_zip, f4_zip, disk_free_bytes=host["disk_free_bytes"])
    return {
        "status": "DRY_RUN_ONLY_NOT_ARMED",
        "reference_source_sha": CANDIDATE_SHA,
        "runtime_files_pinned": count,
        "host": host,
        "preflight": evidence,
        "max_attempts_per_authorization": 1,
        "attempts_started": 0,
        "launch_authorized": False,
        "live_30m_approved": False,
        "orders_enabled": False,
    }
