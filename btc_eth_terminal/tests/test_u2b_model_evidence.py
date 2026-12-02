"""Synthetic model bytes only; no historical performance or training claims."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from h5_experiment_registry import append, canonical, create, sha
from u2_h5_registry_view import RegistryView
from u2b_model_evidence import ModelEvidenceView, digest
from u2b_model_preview_gateway import MODEL_ROUTE, server_for_model_preview


class ModelEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.bundle = self.root / "bundle"
        self.bundle.mkdir()
        self.split = {
            "schema": "u2b_split_policy_v1", "oos_start_ms": 1000,
            "oos_end_ms": 2000, "embargo_ms": 100,
        }
        contents = {
            "dataset_catalog_sha256": ("dataset.json", b'{"fixture":true}'),
            "strategy_code_sha256": ("strategy.source", b"NOT_EXECUTABLE"),
            "cost_policy_sha256": ("cost.json", b'{"fixture":true}'),
            "split_policy_sha256": ("split.json", canonical(self.split)),
            "feature_policy_sha256": ("features.json", b'{"fixture":true}'),
            "model_sha256": ("model.bin", b"OPAQUE_SYNTHETIC_MODEL"),
        }
        pins = {}
        for key, (name, raw) in contents.items():
            (self.bundle / name).write_bytes(raw)
            pins[key] = digest(raw)
        self.manifest = {
            "schema": "u2b_model_evidence_v1", "source_kind": "SYNTHETIC_TEST_ONLY",
            "artifacts": pins, "training_start_ms": 100,
            "training_end_ms": 500, "last_training_label_available_ms": 600,
            "model_available_ms": 800, "oos_start_ms": 1000,
            "oos_end_ms": 2000, "embargo_ms": 100,
        }
        self.view = self.make_view()

    def make_view(self, *, preregister=True, source_kind=None, wrong_lineage=False):
        raw = canonical(self.manifest)
        (self.bundle / "manifest.json").write_bytes(raw)
        pin = digest(raw)
        params = {"model_manifest_sha256": pin if preregister else "0" * 64}
        tid = sha(params)
        lineage = {
            key: self.manifest["artifacts"][key]
            for key in (
                "dataset_catalog_sha256", "strategy_code_sha256",
                "cost_policy_sha256", "split_policy_sha256",
            )
        }
        if wrong_lineage:
            lineage["cost_policy_sha256"] = "0" * 64
        plan = {
            "schema": "h5_experiment_plan_v1",
            "source_kind": source_kind or self.manifest["source_kind"],
            **lineage, "family": "synthetic", "seed": 7,
            "trials": [{"trial_id": tid, "parameters": params}],
        }
        path = self.root / f"journal_{len(list(self.root.glob('*.db')))}.db"
        plan_pin, head = create(path, plan)
        head = append(path, plan_pin, head, {"event": "START", "trial_id": tid})
        head = append(
            path, plan_pin, head,
            {"event": "FAIL", "trial_id": tid, "reason": "MISSING_DATA"},
        )
        return ModelEvidenceView(RegistryView(path, plan_pin, head), self.bundle, pin)

    def test_exact_binding_and_failed_trial_retained(self):
        before = digest(self.view.registry.path.read_bytes())
        r = self.view.read()
        self.assertEqual(r["trial"]["status"], "FAILED")
        self.assertEqual(r["trial"]["failure_code"], "MISSING_DATA")
        self.assertTrue(r["artifact_bytes_verified"])
        self.assertTrue(r["preregistered_trial_binding_verified"])
        for key in (
            "actual_training_provenance_verified", "holdout_independence_verified",
            "point_in_time_features_verified", "cost_realism_verified",
            "result_payloads_verified", "research_admitted",
            "executable_alpha_verified", "orders_enabled",
        ):
            self.assertFalse(r[key])
        self.assertEqual(digest(self.view.registry.path.read_bytes()), before)

    def test_artifact_mutation(self):
        (self.bundle / "model.bin").write_bytes(b"altered")
        with self.assertRaisesRegex(ValueError, "ARTIFACT_MISMATCH"):
            self.view.read()

    def test_manifest_mutation(self):
        (self.bundle / "manifest.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "MANIFEST_MISMATCH"):
            self.view.read()

    def test_posthoc_model_link_rejected(self):
        with self.assertRaisesRegex(ValueError, "MODEL_NOT_PREREGISTERED"):
            self.make_view(preregister=False).read()

    def test_cost_lineage_mismatch(self):
        with self.assertRaisesRegex(ValueError, "PLAN_LINEAGE"):
            self.make_view(wrong_lineage=True).read()

    def test_source_kind_mismatch(self):
        with self.assertRaisesRegex(ValueError, "SOURCE_KIND"):
            self.make_view(source_kind="DEVELOPMENT").read()

    def test_future_model_or_label_rejected(self):
        self.manifest["model_available_ms"] = 1100
        with self.assertRaisesRegex(ValueError, "CAUSAL_DECLARATION"):
            self.make_view().read()

    def test_embargo_overlap(self):
        self.manifest["last_training_label_available_ms"] = 900
        self.manifest["model_available_ms"] = 950
        with self.assertRaisesRegex(ValueError, "CAUSAL_DECLARATION"):
            self.make_view().read()

    def test_split_document_disagrees(self):
        self.manifest["oos_end_ms"] = 2100
        with self.assertRaisesRegex(ValueError, "SPLIT_DECLARATION_MISMATCH"):
            self.make_view().read()

    def test_extra_file_rejected(self):
        (self.bundle / "extra").touch()
        with self.assertRaisesRegex(ValueError, "INVENTORY"):
            self.view.read()

    def test_symlink_rejected(self):
        path = self.bundle / "model.bin"
        target = self.root / "outside"
        target.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(target)
        with self.assertRaisesRegex(ValueError, "UNSAFE_PATH"):
            self.view.read()

    def test_http_same_journal_and_no_write(self):
        server = server_for_model_preview(None, self.view)
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True
        )
        thread.start()

        def cleanup():
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

        self.addCleanup(cleanup)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        with urlopen(base + MODEL_ROUTE, timeout=4) as response:
            model = json.load(response)
        with urlopen(base + "/api/research/registry", timeout=4) as response:
            journal = json.load(response)
        self.assertEqual(model["plan_sha256"], journal["plan_sha256"])
        self.assertEqual(model["head_sha256"], journal["head_sha256"])
        for request, expected in (
            (base + MODEL_ROUTE + "?path=other", (400,)),
            (Request(base + MODEL_ROUTE, data=b"{}", method="POST"), (405, 501)),
        ):
            with self.assertRaises(HTTPError) as error:
                urlopen(request, timeout=4)
            self.assertIn(error.exception.code, expected)
        (self.bundle / "model.bin").write_bytes(b"altered")
        with self.assertRaises(HTTPError) as error:
            urlopen(base + MODEL_ROUTE, timeout=4)
        self.assertEqual(error.exception.code, 503)
        self.assertNotIn(str(self.root), error.exception.read().decode())
