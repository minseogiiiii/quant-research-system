import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from p0f4_offline_policy import PolicyRejected
from p0f4_one_shot import DEVELOPMENT_REF, REPOSITORY, Envelope, Reservation
from p0f4_receiver_scope import reserve_receiver_scope

MODULE = Path(__file__).resolve().parents[1] / "scripts/p0f4_receiver_scope.mjs"
JS = (
    f"import {{requireReceiverScope}} from {json.dumps(MODULE.as_uri())};"
    "const r=requireReceiverScope(Number(process.argv[1]));"
    "process.stdout.write(JSON.stringify(r));"
)
PIN = "b" * 64


def node_read(fd):
    return subprocess.run(
        ["node", "--input-type=module", "-e", JS, str(fd)],
        env={"PATH": os.environ["PATH"]},
        pass_fds=(fd,),
        capture_output=True,
        timeout=4,
        check=False,
    )


def pipe_read(raw):
    reader, writer = os.pipe()
    try:
        with os.fdopen(writer, "wb") as stream:
            stream.write(raw)
        return node_read(reader)
    finally:
        os.close(reader)


def make_reservation():
    now = int(time.time())
    envelope = Envelope(REPOSITORY, DEVELOPMENT_REF, "a" * 40, 250, 1)
    return Reservation("c" * 64, envelope, PIN, now - 2, now + 60)


class ReceiverScopeTests(unittest.TestCase):
    def test_real_child_private_pipe_accepts_one_parent_reserved_scope(self):
        approved = make_reservation()
        with tempfile.TemporaryDirectory() as ledger:
            frame = reserve_receiver_scope(
                ledger, approved, approved.envelope, runtime_receipt_sha=PIN
            )
            result = pipe_read(frame)
            self.assertEqual(result.returncode, 0, result.stderr)
            decoded = json.loads(result.stdout)
            self.assertEqual(decoded["duration_s"], 1800)
            self.assertEqual(decoded["message_limit"], 200_000)
            self.assertEqual(decoded["byte_limit"], 500_000_000)
            self.assertEqual(decoded["reconnect_limit"], 0)
            self.assertFalse(decoded["orders_enabled"])
            with self.assertRaisesRegex(PolicyRejected, "ALREADY_CONSUMED"):
                reserve_receiver_scope(
                    ledger, approved, approved.envelope, runtime_receipt_sha=PIN
                )

    def test_child_rejects_tamper_parent_drift_expiry_and_oversized_wire(self):
        approved = make_reservation()
        with tempfile.TemporaryDirectory() as ledger:
            frame = reserve_receiver_scope(
                ledger, approved, approved.envelope, runtime_receipt_sha=PIN
            )
        base = json.loads(frame)
        faults = (
            frame[:-1],
            frame + b" ",
            b"x" * 513,
            frame.replace(b'"duration_s":1800', b'"duration_s":1800,"duration_s":1800'),
        )
        changes = (
            {"parent_pid": os.getpid() + 1},
            {"duration_s": 18000},
            {"byte_limit": 500_000_001},
            {"reconnect_limit": 1},
            {"orders_enabled": True},
            {"expires_s": int(time.time()) - 1},
            {"expires_s": int(time.time()) + 90},
            {"command": "/bin/example"},
        )
        faults += tuple(
            (
                json.dumps(base | delta, sort_keys=True, separators=(",", ":")) + "\n"
            ).encode()
            for delta in changes
        )
        for raw in faults:
            with self.subTest(raw=raw):
                result = pipe_read(raw)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"P0F4_RECEIVER_SCOPE_REJECTED", result.stderr)
                self.assertFalse(result.stdout)

    def test_empty_pipe_with_writer_open_is_rejected_without_waiting(self):
        reader, writer = os.pipe()
        try:
            result = node_read(reader)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"P0F4_RECEIVER_SCOPE_REJECTED", result.stderr)
        finally:
            os.close(reader)
            os.close(writer)

    def test_regular_file_is_not_a_parent_pipe(self):
        with tempfile.TemporaryFile() as stream:
            result = node_read(stream.fileno())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"P0F4_RECEIVER_SCOPE_REJECTED", result.stderr)
