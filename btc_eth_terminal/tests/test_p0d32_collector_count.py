"""Strict original collector, synthetic heartbeats only, real archive count cap."""

import hashlib
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from p0d32_offline_policy import BUDGET, MESSAGES, PREFLIGHT, intake_fence
from p0f_public_180s import COLLECTOR, MOCK


class CollectorCountTests(unittest.TestCase):
    def test_200000_records_seal_next_is_never_accepted(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP")) as td:
            work = Path(td)
            volume = os.statvfs(work)
            self.assertGreaterEqual(volume.f_bavail * volume.f_frsize, PREFLIGHT)
            env = {
                "PATH": os.environ["PATH"],
                "P0E_QUARANTINE_CANDIDATE": "1",
                "P0F4_QUALIFICATION_MODE": "fixture-v1",
                "SOAK_TEST_FIXTURE": "1",
                "V36_TAP_FIXTURE_MODE": "1",
                "Q292_SYNTHETIC_FAULT": "count_cap",
                "SOAK_DURATION_SECONDS": "35",
                "SOAK_RAW_BUDGET_BYTES": str(BUDGET),
                "SOAK_ARCHIVE_BUDGET_BYTES": str(BUDGET),
            }
            start = time.monotonic_ns()
            run = subprocess.run(
                ["node", "--import", str(MOCK), str(COLLECTOR)],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                timeout=42,
                check=False,
            )
            elapsed = time.monotonic_ns() - start
            self.assertEqual(run.returncode, 2, (run.stdout, run.stderr))
            (path,) = work.glob("soak_evidence/*/manifest.json")
            m = json.loads(path.read_bytes())
            self.assertTrue(m["finished"])
            self.assertTrue(m["synthetic_fixture"])
            self.assertFalse(m["ready_for_research"])
            self.assertFalse(m["orders_enabled"])
            self.assertEqual(m["finish_reason"], "NONRECOVERABLE_STORAGE_LIMIT")
            self.assertEqual(m["total_reconnects"], 0)
            self.assertEqual(m["messages"], MESSAGES)
            self.assertEqual(
                (work / "synthetic-count-attempts").read_text(), str(MESSAGES + 1)
            )
            (conn,) = m["connections"]
            self.assertEqual(conn["state"], "QUARANTINED")
            self.assertEqual(conn["last_sequence"], MESSAGES - 1)
            (fault,) = m["faults"]
            self.assertEqual(fault["reason"], "SOURCE:Error: SIZE_CAP")
            self.assertFalse(conn["became_ready"])
            receipt = conn["rejected_raw_receipt"]
            self.assertEqual(receipt["status"], "RETAINED")
            self.assertEqual(receipt["connection_id"], 0)
            self.assertRegex(receipt["file"], r"^rejected_0_[0-9a-f-]{36}\.txt$")
            rejected_path = path.parent / receipt["file"]
            self.assertLess(rejected_path.stat().st_size, 1024)
            rejected = rejected_path.read_bytes()
            self.assertEqual(len(rejected), receipt["retained_bytes"])
            self.assertEqual(len(rejected), receipt["raw_bytes"])
            self.assertEqual(
                hashlib.sha256(rejected).hexdigest(), receipt["raw_sha256"]
            )
            rejected_event = json.loads(rejected)
            self.assertEqual(rejected_event["sequence_num"], MESSAGES)
            self.assertEqual(
                rejected_event["events"], [{"heartbeat_counter": MESSAGES + 1}]
            )
            count = raw = encoded = 0
            for chunk in m["chunks"]:
                digest = hashlib.sha256()
                first, previous_bytes = count, encoded
                self.assertEqual(chunk["connection_id"], 0)
                self.assertEqual(chunk["first_sequence"], first)
                with (path.parent / chunk["file"]).open("rb") as stream:
                    for row in stream:
                        digest.update(row)
                        witness = json.loads(row)
                        payload = witness["raw_text"].encode()
                        self.assertEqual(
                            witness["sha256"], hashlib.sha256(payload).hexdigest()
                        )
                        event = json.loads(payload)
                        self.assertEqual(witness["connection_id"], 0)
                        self.assertEqual(event["channel"], "heartbeats")
                        self.assertEqual(event["sequence_num"], count)
                        self.assertEqual(
                            event["events"], [{"heartbeat_counter": count + 1}]
                        )
                        count += 1
                        raw += len(payload)
                        encoded += len(row)
                self.assertEqual(chunk["last_sequence"], count - 1)
                self.assertEqual(chunk["messages"], count - first)
                self.assertEqual(chunk["archived_line_bytes"], encoded - previous_bytes)
                self.assertEqual(chunk["archive_sha256"], digest.hexdigest())
            self.assertEqual(count, MESSAGES)
            self.assertEqual(raw, m["bytes"])
            self.assertEqual(encoded, m["resource_telemetry"]["archived_jsonl_bytes"])
            self.assertLess(encoded, BUDGET)
            self.assertEqual(
                intake_fence(
                    raw=raw,
                    archived=encoded,
                    messages=count,
                    rss=1,
                    free_bytes=volume.f_bavail * volume.f_frsize,
                    next_raw=100,
                    next_line=320,
                ),
                "D32_MESSAGE_FENCE",
            )
            print(
                "D32_COLLECTOR_COUNT",
                json.dumps(
                    {
                        "synthetic": True,
                        "sealed_messages": count,
                        "raw_bytes": raw,
                        "encoded_bytes": encoded,
                        "attempted_messages": count + 1,
                        "child_returncode": run.returncode,
                        "process_elapsed_ns": elapsed,
                        "market_observation_verified": False,
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
