"""Bounded registered result evidence, not a trade or source authenticity audit."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from f2_research_contract import metric_witness, regular_returns
from f7_pnl_attribution import COSTS
from h5_experiment_registry import canonical, series_hash
from independent_soak_replay import strict_json
from u2b_model_evidence import (
    PRE_PACKET_LEFT_CLOSED,
    RIGHT_CLOSED,
    ModelEvidenceView,
    digest,
    read_bytes,
)

SCALE = 10**12
MAX_ROWS = 10_000
MAX_BYTES = 4_000_000
KEYS = {
    "schema", "source_kind", "model_manifest_sha256", "trial_id",
    "return_basis", "return_unit_scale", "timestamps", "interval_ms",
    "gross_return_units", "cost_return_units", "net_returns",
}


def require(ok, reason):
    if not ok:
        raise ValueError("U2C_" + reason)


@dataclass(frozen=True)
class ResultEvidenceView:
    model: ModelEvidenceView
    path: Path

    def read(self):
        model = self.model.read()
        trial = model["trial"]
        require(trial["status"] == "COMPLETE", "TRIAL_NOT_COMPLETE")
        raw = read_bytes(self.path, MAX_BYTES)
        require(digest(raw) == trial["result_sha256"], "RESULT_PIN")
        result = strict_json(raw)
        require(
            type(result) is dict
            and raw == canonical(result)
            and (
                (
                    set(result) == KEYS
                    and result["schema"] == "u2c_registered_result_v1"
                    and model["return_clock"] == RIGHT_CLOSED
                )
                or (
                    set(result) == KEYS | {"return_clock"}
                    and result["schema"] == "u2c_registered_result_v2"
                    and result["return_clock"] == PRE_PACKET_LEFT_CLOSED
                    and model["return_clock"] == PRE_PACKET_LEFT_CLOSED
                )
            )
            and result["source_kind"] == model["source_kind"]
            and result["model_manifest_sha256"] == model["model_manifest_sha256"]
            and result["trial_id"] == trial["trial_id"]
            and result["return_basis"] == "REGULAR_NET_PORTFOLIO_RETURNS"
            and type(result["return_unit_scale"]) is int
            and result["return_unit_scale"] == SCALE,
            "RESULT_SCHEMA_OR_BINDING",
        )
        times = result["timestamps"]
        interval = result["interval_ms"]
        gross = result["gross_return_units"]
        costs = result["cost_return_units"]
        net = result["net_returns"]
        clock = model["declared_clock"]
        start, stop = clock["oos_start_ms"], clock["oos_end_ms"]
        require(
            type(times) is list
            and 2 <= len(times) <= MAX_ROWS
            and type(interval) is int
            and 0 < interval <= 365 * 86400000
            and (stop - start) == len(times) * interval
            and all(
                type(t) is int and t == start + (i + 1) * interval
                for i, t in enumerate(times)
            ),
            "COMPLETE_OOS_GRID",
        )
        n = len(times)
        require(
            type(gross) is list and len(gross) == n
            and all(type(v) is int and abs(v) <= SCALE // 4 for v in gross)
            and type(costs) is dict and set(costs) == set(COSTS)
            and all(
                type(v) is list and len(v) == n
                and all(type(c) is int and 0 <= c <= SCALE // 4 for c in v)
                for v in costs.values()
            )
            and type(net) is list and len(net) == n
            and all(
                type(v) in (int, float) and math.isfinite(v) and abs(v) <= .25
                for v in net
            ),
            "RETURN_OR_COST_SCHEMA",
        )
        for i, value in enumerate(net):
            expected = gross[i] - sum(costs[k][i] for k in COSTS)
            require(value == expected / SCALE, "NET_COST_IDENTITY")
        require(
            series_hash(net, times, interval) == trial["return_series_sha256"],
            "SERIES_PIN",
        )
        # Existing F2 grid/finite validation and sample Sharpe convention.
        regular_returns(net, times, interval)
        witness = metric_witness(net, times, interval)
        equity = peak = 1.0
        drawdown = 0.0
        for value in net:
            equity *= 1.0 + value
            require(math.isfinite(equity) and equity > 0, "EQUITY_RANGE")
            peak = max(peak, equity)
            drawdown = max(drawdown, 1.0 - equity / peak)
        require(
            all(v is None or math.isfinite(v) for v in (
                witness["sample_sharpe"], witness["population_sharpe"]
            )),
            "METRIC_NONFINITE",
        )
        return {
            "schema": "u2c_result_evidence_view_v1",
            "source_kind": model["source_kind"],
            "model_manifest_sha256": model["model_manifest_sha256"],
            "plan_sha256": model["plan_sha256"],
            "head_sha256": model["head_sha256"],
            "trial_id": trial["trial_id"],
            "result_sha256": trial["result_sha256"],
            "return_series_sha256": trial["return_series_sha256"],
            "return_clock": model["return_clock"],
            "interval_ms": interval,
            "observations": n,
            "oos_start_ms": start,
            "oos_end_ms": stop,
            "declared_net_total_return": equity - 1.0,
            "declared_net_max_drawdown": drawdown,
            "declared_net_metrics": witness,
            "arithmetic_cost_return_sums": {
                k: sum(costs[k]) / SCALE for k in COSTS
            },
            "cost_sum_is_not_cash_pnl": True,
            "result_payload_bytes_verified": True,
            "return_series_pin_verified": True,
            "complete_declared_oos_grid_verified": True,
            "declared_net_cost_arithmetic_verified": True,
            "actual_execution_costs_verified": False,
            "actual_market_data_provenance_verified": False,
            "actual_training_provenance_verified": False,
            "holdout_independence_verified": False,
            "all_research_trials_verified": False,
            "research_admitted": False,
            "executable_alpha_verified": False,
            "orders_enabled": False,
        }
