"""U2 preview: actual H5 journal and existing loopback HTTP server."""
import hashlib
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from h5_experiment_registry import append, create, sha
from u2_h5_registry_view import RegistryView
from u2_registry_preview_gateway import ROUTE, server_for_registry_preview
from v35_replay_service import StateRejected


def fixture_plan():
    return {
        "schema": "h5_experiment_plan_v1",
        "source_kind": "SYNTHETIC_TEST_ONLY",
        "dataset_catalog_sha256": "a" * 64,
        "strategy_code_sha256": "b" * 64,
        "cost_policy_sha256": "c" * 64,
        "split_policy_sha256": "d" * 64,
        "family": "U2_SYNTHETIC_ONLY",
        "seed": 7,
        "trials": [
            {"trial_id": sha({"i": i}), "parameters": {"i": i}}
            for i in range(3)
        ],
    }


class RegistryPreviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / "registry.db"
        plan = fixture_plan()
        self.pin, head = create(self.path, plan)
        first, second, _ = (t["trial_id"] for t in plan["trials"])
        self.original_head = head
        for event in (
            {"event": "START", "trial_id": first},
            {
                "event": "COMPLETE",
                "trial_id": first,
                "return_series_sha256": "e" * 64,
                "result_sha256": "f" * 64,
            },
            {"event": "START", "trial_id": second},
            {"event": "FAIL", "trial_id": second, "reason": "MISSING_DATA"},
        ):
            head = append(self.path, self.pin, head, event)
        self.view = RegistryView(self.path, self.pin, head)

    def digest(self):
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def serve(self, view):
        server = server_for_registry_preview(None, view)
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()

        def shutdown():
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

        self.addCleanup(shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}"

    def test_verified_metadata_not_verified_results(self):
        before = self.digest()
        result = self.view.read()
        self.assertEqual(result["event_count"], 5)
        self.assertEqual(
            result["trial_counts"],
            {"PLANNED": 1, "RUNNING": 0, "COMPLETE": 1, "FAILED": 1},
        )
        self.assertEqual(result["trials"][1]["failure_code"], "MISSING_DATA")
        self.assertEqual(result["trials"][0]["result_sha256"], "f" * 64)
        self.assertNotIn("parameters", result["trials"][0])
        self.assertTrue(result["journal_chain_verified"])
        for flag in (
            "result_payloads_verified", "research_admitted", "orders_enabled",
            "historical_r14_imported", "executable_alpha_verified",
        ):
            self.assertFalse(result[flag])
        self.assertEqual(self.digest(), before)
        self.assertEqual(
            {p.name for p in self.path.parent.iterdir()}, {self.path.name}
        )

    def test_wrong_plan(self):
        with self.assertRaises(ValueError):
            RegistryView(self.path, "0" * 64, self.view.head_sha256).read()

    def test_stale_head(self):
        with self.assertRaisesRegex(ValueError, "U2_HEAD_MISMATCH"):
            RegistryView(self.path, self.pin, self.original_head).read()

    def test_tampered_digest(self):
        with sqlite3.connect(self.path) as db:
            db.execute("DROP TRIGGER no_update")
            db.execute("UPDATE journal SET digest=? WHERE idx=2", ("0" * 64,))
        with self.assertRaises(ValueError):
            self.view.read()

    def test_missing_journal(self):
        with self.assertRaises(ValueError):
            RegistryView(
                self.path.with_name("absent.db"), self.pin, self.view.head_sha256
            ).read()

    def test_symlink(self):
        alias = self.path.with_name("alias.db")
        alias.symlink_to(self.path)
        with self.assertRaises(ValueError):
            RegistryView(alias, self.pin, self.view.head_sha256).read()

    def test_unsealed_sidecar(self):
        Path(str(self.path) + "-wal").touch()
        with self.assertRaises(ValueError):
            self.view.read()

    def test_http_metadata_and_existing_health(self):
        before = self.digest()
        base = self.serve(self.view)
        with urlopen(base + ROUTE, timeout=4) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            data = json.load(response)
        self.assertEqual(data, self.view.read())
        with self.assertRaises(HTTPError) as error:
            urlopen(base + "/api/v35/health", timeout=4)
        self.assertEqual(error.exception.code, 503)
        self.assertEqual(self.digest(), before)

    def test_http_rejects_path_query(self):
        base = self.serve(self.view)
        with self.assertRaises(HTTPError) as error:
            urlopen(base + ROUTE + "?path=other.db", timeout=4)
        self.assertEqual(error.exception.code, 400)

    def test_http_no_write(self):
        before = self.digest()
        base = self.serve(self.view)
        with self.assertRaises(HTTPError) as error:
            urlopen(Request(base + ROUTE, data=b"{}", method="POST"), timeout=4)
        self.assertIn(error.exception.code, (405, 501))
        self.assertEqual(self.digest(), before)

    def test_unconfigured_and_rejected(self):
        for view in (None, RegistryView(self.path, self.pin, self.original_head)):
            with self.subTest(view=view is None):
                base = self.serve(view)
                with self.assertRaises(HTTPError) as error:
                    urlopen(base + ROUTE, timeout=4)
                self.assertEqual(error.exception.code, 503)
                result = json.load(error.exception)
                self.assertFalse(result["research_admitted"])
                self.assertNotIn(str(self.path), json.dumps(result))

    def test_nonloopback_denied(self):
        with self.assertRaises(StateRejected):
            server_for_registry_preview(None, self.view, host="0.0.0.0")
