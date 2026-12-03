"""Exact-boundary packets and preregistered clock version controls."""
import copy
import unittest
from decimal import Decimal

import test_u2b_model_evidence as model_fixture
import test_u2c_result_evidence as result_fixture
from f6_liquidity_recovery import project
from f7_pnl_attribution import COSTS, summarize
from h5_experiment_registry import canonical, sha
from test_u2d_f7_execution_evidence import fixture
from u2b_model_evidence import PRE_PACKET_LEFT_CLOSED, digest
from u2d_f7_execution_evidence import attribute, execute


class BoundaryContractTests(unittest.TestCase):
    def boundary_fixture(self):
        rows, policy = fixture()
        # Keep the original signal history, make entry and exit packets occur
        # exactly at the next grid boundary. GRID is emitted before that packet.
        policy["latency_ms"] = 100
        policy["tolerance_ms"] = 100
        rows = [(seq, 1500 if t == 1450 else 1700 if t == 1650 else t, wire)
                for seq, t, wire in rows]
        # Ensure a post-exit mark even when the exit is on the last old grid.
        last_seq, _, wire = rows[-1]
        rows.append((last_seq + 1, 1850, copy.deepcopy(wire)))
        return rows, policy

    def test_actual_exact_boundary_replay(self):
        rows, policy = self.boundary_fixture()
        trace = []
        report = project(rows, "BTC-USD", policy, trace=trace)
        fills = [r["time"] for r in trace if r["kind"] in ("BUY", "SELL")]
        self.assertEqual(len(fills), 2)
        self.assertTrue(any(t % 100 == 0 for t in fills))
        with self.assertRaisesRegex(ValueError, "FILL_ON_GRID_OR_OUTSIDE_BAR"):
            execute(lambda: iter(rows), "BTC-USD", policy)
        result = execute(
            lambda: iter(rows), "BTC-USD", policy,
            return_clock=PRE_PACKET_LEFT_CLOSED,
        )
        bars = result["bars"]
        _, original = summarize(rows, "BTC-USD", policy)
        self.assertEqual(bars["exact_net_returns"], original["returns"])
        self.assertEqual(result["return_clock"], PRE_PACKET_LEFT_CLOSED)
        expected = {
            t for t in bars["timestamps"]
            if any(t - bars["interval_ms"] <= f < t for f in fills)
        }
        actual = {
            t for i, t in enumerate(bars["timestamps"])
            if any(bars["cost_return_units"][k][i] for k in COSTS)
        }
        self.assertEqual(actual, expected)

    def test_non_boundary_legacy_parity(self):
        rows, policy = fixture()
        a = execute(lambda: iter(rows), "BTC-USD", policy)
        b = execute(
            lambda: iter(rows), "BTC-USD", policy,
            return_clock=PRE_PACKET_LEFT_CLOSED,
        )
        self.assertEqual(a["bars"], b["bars"])

    def test_final_boundary_fill_not_silently_dropped(self):
        rows, policy = self.boundary_fixture()
        trace = []
        report = project(rows, "BTC-USD", policy, trace=trace)
        sell = next(i for i, r in enumerate(trace) if r["kind"] == "SELL")
        with self.assertRaisesRegex(ValueError, "FINAL_GRID_NOT_FLAT"):
            attribute(trace[:sell + 1], report, return_clock=PRE_PACKET_LEFT_CLOSED)

    def test_unknown_clock_rejected(self):
        with self.assertRaisesRegex(ValueError, "CLOCK_POLICY"):
            attribute([], {}, return_clock="UNDEFINED")

    def test_boundary_costs_are_not_duplicated(self):
        rows, policy = self.boundary_fixture()
        result = execute(
            lambda: iter(rows), "BTC-USD", policy,
            return_clock=PRE_PACKET_LEFT_CLOSED,
        )
        _, original = summarize(rows, "BTC-USD", policy)
        for key in COSTS:
            self.assertEqual(
                Decimal(result["bars"]["total_quote_costs"][key]),
                Decimal(original["totals"][key]),
            )


class ClockRegistrationTests(unittest.TestCase):
    def setUp(self):
        f = result_fixture.ResultEvidenceTests(
            "test_exact_bytes_series_cost_and_equity"
        )
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.f = f

    def v2_model(self):
        # Use the original H5 fixture factory to bind the versioned split
        # document and its digest before registering the result.
        mf = model_fixture.ModelEvidenceTests(
            "test_exact_binding_and_failed_trial_retained"
        )
        self.addCleanup(mf.doCleanups)
        mf.setUp()
        split = copy.deepcopy(mf.split)
        split["schema"] = "u2b_split_policy_v2"
        split["return_clock"] = PRE_PACKET_LEFT_CLOSED
        raw = canonical(split)
        (mf.bundle / "split.json").write_bytes(raw)
        mf.manifest["artifacts"]["split_policy_sha256"] = digest(raw)
        self.f.model = mf.make_view()
        model = self.f.model.read()
        self.f.payload["model_manifest_sha256"] = model["model_manifest_sha256"]
        self.f.payload["trial_id"] = sha({
            "model_manifest_sha256": model["model_manifest_sha256"]
        })
        return model

    def v2_payload(self):
        self.f.payload["schema"] = "u2c_registered_result_v2"
        self.f.payload["return_clock"] = PRE_PACKET_LEFT_CLOSED

    def test_v2_result_requires_v2_pinned_split(self):
        self.v2_payload()
        with self.assertRaisesRegex(ValueError, "RESULT_SCHEMA_OR_BINDING"):
            self.f.make_view().read()

    def test_registered_v2_roundtrip(self):
        model = self.v2_model()
        self.v2_payload()
        view = self.f.make_view().read()
        self.assertEqual(model["return_clock"], PRE_PACKET_LEFT_CLOSED)
        self.assertEqual(view["return_clock"], PRE_PACKET_LEFT_CLOSED)
        self.assertTrue(view["return_series_pin_verified"])
        self.assertFalse(view["research_admitted"])

    def test_v2_plan_cannot_publish_v1_result(self):
        self.v2_model()
        with self.assertRaisesRegex(ValueError, "RESULT_SCHEMA_OR_BINDING"):
            self.f.make_view().read()

    def test_v2_invalid_clock_rejected(self):
        self.v2_model()
        self.v2_payload()
        self.f.payload["return_clock"] = "BAR_END_RIGHT_CLOSED"
        with self.assertRaisesRegex(ValueError, "RESULT_SCHEMA_OR_BINDING"):
            self.f.make_view().read()

    def test_original_v1_semantics_retained(self):
        result = self.f.view.read()
        self.assertEqual(result["return_clock"], "BAR_END_RIGHT_CLOSED")
