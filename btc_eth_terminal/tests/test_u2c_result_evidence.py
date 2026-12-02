"""Real SQLite/result bytes, synthetic returns and negative controls only."""
import json
import math
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import test_u2b_model_evidence as model_fixture
from f7_pnl_attribution import COSTS
from h5_experiment_registry import append, canonical, create, series_hash, sha
from u2_h5_registry_view import RegistryView
from u2b_model_evidence import ModelEvidenceView, digest
from u2c_result_evidence import SCALE, ResultEvidenceView
from u2c_result_preview_gateway import RESULT_ROUTE, server_for_result_preview


class ResultEvidenceTests(unittest.TestCase):
    def setUp(self):
        fixture = model_fixture.ModelEvidenceTests(
            "test_exact_binding_and_failed_trial_retained"
        )
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.model = fixture.view
        model = self.model.read()
        self.payload = {
            "schema": "u2c_registered_result_v1",
            "source_kind": model["source_kind"],
            "model_manifest_sha256": model["model_manifest_sha256"],
            "trial_id": model["trial"]["trial_id"],
            "return_basis": "REGULAR_NET_PORTFOLIO_RETURNS",
            "return_unit_scale": SCALE,
            "timestamps": [1050 + 50 * i for i in range(20)],
            "interval_ms": 50,
            "gross_return_units": [
                (2 if i % 2 == 0 else -1) * 10**9 for i in range(20)
            ],
            "cost_return_units": {k: [10**7] * 20 for k in COSTS},
            "net_returns": [
                ((2 if i % 2 == 0 else -1) * 10**9 - 4 * 10**7) / SCALE
                for i in range(20)
            ],
        }
        self.path = fixture.root / "result.json"
        self.view = self.make_view()

    def make_view(self, *, wrong_series=False, complete=True):
        raw = canonical(self.payload)
        self.path.write_bytes(raw)
        model = self.model.read()
        params = {"model_manifest_sha256": model["model_manifest_sha256"]}
        tid = sha(params)
        plan = {
            "schema": "h5_experiment_plan_v1",
            "source_kind": model["source_kind"],
            **{
                key: model["artifacts"][key]
                for key in (
                    "dataset_catalog_sha256", "strategy_code_sha256",
                    "cost_policy_sha256", "split_policy_sha256",
                )
            },
            "family": "synthetic", "seed": 7,
            "trials": [{"trial_id": tid, "parameters": params}],
        }
        root = self.path.parent
        path = root / f"result_journal_{len(list(root.glob('*.db')))}.db"
        pin, head = create(path, plan)
        head = append(path, pin, head, {"event": "START", "trial_id": tid})
        if complete:
            series = series_hash(
                self.payload["net_returns"], self.payload["timestamps"],
                self.payload["interval_ms"],
            )
            event = {
                "event": "COMPLETE", "trial_id": tid,
                "result_sha256": digest(raw),
                "return_series_sha256": "0" * 64 if wrong_series else series,
            }
        else:
            event = {"event": "FAIL", "trial_id": tid, "reason": "MISSING_DATA"}
        head = append(path, pin, head, event)
        view = ModelEvidenceView(
            RegistryView(path, pin, head), self.model.root, self.model.manifest_sha256
        )
        return ResultEvidenceView(view, self.path)

    def test_exact_bytes_series_cost_and_equity(self):
        before = self.path.read_bytes()
        journal = self.view.model.registry.path
        db_before = journal.read_bytes()
        result = self.view.read()
        values = self.payload["net_returns"]
        self.assertAlmostEqual(
            result["declared_net_total_return"], math.prod(1 + x for x in values) - 1
        )
        self.assertAlmostEqual(result["declared_net_max_drawdown"], .00104)
        self.assertEqual(result["observations"], 20)
        self.assertEqual(result["arithmetic_cost_return_sums"]["fee_cost"], .0002)
        self.assertTrue(result["declared_net_cost_arithmetic_verified"])
        self.assertTrue(result["return_series_pin_verified"])
        for key in (
            "actual_execution_costs_verified", "actual_training_provenance_verified",
            "holdout_independence_verified", "research_admitted",
            "executable_alpha_verified", "orders_enabled",
        ):
            self.assertFalse(result[key])
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(db_before, journal.read_bytes())

    def test_raw_result_mutation(self):
        self.path.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "RESULT_PIN"):
            self.view.read()

    def test_failed_trial(self):
        with self.assertRaisesRegex(ValueError, "TRIAL_NOT_COMPLETE"):
            self.make_view(complete=False).read()

    def test_wrong_series_pin(self):
        with self.assertRaisesRegex(ValueError, "SERIES_PIN"):
            self.make_view(wrong_series=True).read()

    def test_rehashed_cost_inconsistency(self):
        self.payload["cost_return_units"]["fee_cost"][0] += 1
        with self.assertRaisesRegex(ValueError, "NET_COST_IDENTITY"):
            self.make_view().read()

    def test_negative_cost(self):
        self.payload["cost_return_units"]["fee_cost"][0] = -1
        with self.assertRaisesRegex(ValueError, "RETURN_OR_COST_SCHEMA"):
            self.make_view().read()

    def test_missing_bar(self):
        self.payload["timestamps"][2] += 1
        with self.assertRaisesRegex(ValueError, "COMPLETE_OOS_GRID"):
            self.make_view().read()

    def test_truncated_window(self):
        self.payload["timestamps"].pop()
        with self.assertRaisesRegex(ValueError, "COMPLETE_OOS_GRID"):
            self.make_view().read()

    def test_wrong_model(self):
        self.payload["model_manifest_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "RESULT_SCHEMA_OR_BINDING"):
            self.make_view().read()

    def test_source_kind_mismatch(self):
        self.payload["source_kind"] = "DEVELOPMENT"
        with self.assertRaisesRegex(ValueError, "RESULT_SCHEMA_OR_BINDING"):
            self.make_view().read()

    def test_bool_cost_rejected(self):
        self.payload["cost_return_units"]["fee_cost"][0] = False
        with self.assertRaisesRegex(ValueError, "RETURN_OR_COST_SCHEMA"):
            self.make_view().read()

    def test_http_all_three_views_and_no_write(self):
        server = server_for_result_preview(None, self.view)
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
        rows = []
        for route in ("/api/research/registry", "/api/research/model", RESULT_ROUTE):
            with urlopen(base + route, timeout=4) as response:
                rows.append(json.load(response))
        self.assertEqual(len({r["head_sha256"] for r in rows}), 1)
        self.assertEqual(rows[1]["trial"]["trial_id"], rows[2]["trial_id"])
        self.assertFalse(rows[2]["research_admitted"])
        for req, codes in (
            (base + RESULT_ROUTE + "?file=other", (400,)),
            (Request(base + RESULT_ROUTE, data=b"{}", method="POST"), (405, 501)),
        ):
            with self.assertRaises(HTTPError) as error:
                urlopen(req, timeout=4)
            self.assertIn(error.exception.code, codes)
        self.path.write_bytes(b"{}")
        with self.assertRaises(HTTPError) as error:
            urlopen(base + RESULT_ROUTE, timeout=4)
        self.assertEqual(error.exception.code, 503)
        self.assertNotIn(str(self.path), error.exception.read().decode())
