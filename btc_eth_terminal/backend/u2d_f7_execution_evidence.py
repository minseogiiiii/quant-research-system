"""Bounded F6/F7 execution trace to U2-C-compatible return columns.

Hypothetical single-product displayed-depth accounting only. No live fills,
model registration, independently authenticated packets or OOS approval.
"""
from __future__ import annotations

import hashlib
import math
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from fractions import Fraction

from f6_liquidity_recovery import project
from f7_pnl_attribution import COSTS, close, summarize
from h5_experiment_registry import canonical
from u2b_model_evidence import PRE_PACKET_LEFT_CLOSED
from u2c_result_evidence import MAX_ROWS, SCALE

MAX_PACKETS = 200_000
MAX_PACKET_BYTES = 8_000_000
MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_TRACE = 50_000
ZERO = Decimal(0)
LEGACY_CLOCK = "BAR_END_RIGHT_CLOSED_NO_BOUNDARY_FILLS"


def need(ok, why):
    if not ok:
        raise ValueError("U2D_" + why)


def dec(v):
    need(type(v) is str, "DECIMAL_TYPE")
    x = Decimal(v)
    need(x.is_finite(), "DECIMAL_FINITE")
    return x


def quantize(v):
    return int((v * SCALE).to_integral_value(rounding=ROUND_HALF_EVEN))


class BoundedTrace(list):
    def append(self, row):
        need(len(self) < MAX_TRACE, "TRACE_BOUND")
        super().append(row)


def session_units(initial, final, drawdown):
    # Exact rational rounding, even if the division has no terminating decimal.
    scale = SCALE / Fraction(initial)
    return {
        "net_units": round((Fraction(final) - Fraction(initial)) * scale),
        "drawdown_units": math.ceil(Fraction(drawdown) * scale),
    }


def attribute(trace, report, *, return_clock=LEGACY_CLOCK, session_score=False):
    """Independent scalar ledger with mark-to-mid and exact per-fill costs."""
    need(return_clock in (LEGACY_CLOCK, PRE_PACKET_LEFT_CLOSED), "CLOCK_POLICY")
    with localcontext() as ctx:
        ctx.prec = 80
        initial = dec(report["baseline_cash"])
        cash, qty, mid = initial, ZERO, None
        peak, worst = initial, ZERO
        prior_equity = None
        prior_grid = None
        first_grid = None
        last_fill = None
        gross = ZERO
        costs = dict.fromkeys(COSTS, ZERO)
        total_costs = dict.fromkeys(COSTS, ZERO)
        timestamps, gross_units, net_returns = [], [], []
        cost_units = {k: [] for k in COSTS}
        exact_net_returns = []
        fills = 0
        net_cash = ZERO
        max_rounding_units = ZERO
        interval = report["policy"]["step_ms"]

        def mark(price):
            nonlocal mid, gross
            if qty:
                need(mid is not None and price is not None, "MISSING_HELD_MARK")
                gross += qty * (price - mid)
            mid = price

        for row in trace:
            kind = row["kind"]
            if kind in ("BUY", "SELL"):
                t = row["time"]
                need(
                    prior_grid is not None
                    and t < prior_grid + interval
                    and (
                        prior_grid < t
                        or (return_clock == PRE_PACKET_LEFT_CLOSED and prior_grid == t)
                    ),
                    "FILL_ON_GRID_OR_OUTSIDE_BAR",
                )
                need(last_fill is None or t >= last_fill, "FILL_ORDER")
                need(row["decision_ms"] < t, "FILL_CAUSAL_ORDER")
                q = row["quote"]
                need(q["status"] == "INDICATIVE_FULL_DEPTH_QUOTE", "QUOTE")
                size = dec(q["requested_base"])
                price = dec(q["mid"])
                touch = dec(q["touch"])
                walked = dec(q["gross_quote"])
                adjusted = dec(q["adverse_adjusted_quote"])
                fee = dec(q["assumed_fee_quote"])
                amount = dec(q["all_in_quote"])
                direction = 1 if kind == "BUY" else -1
                need(
                    min(size, price, touch, walked, adjusted, amount) > 0
                    and fee >= 0
                    and close(amount, adjusted + direction * fee),
                    "FILL_CASHFLOW",
                )
                mark(price)
                fill_costs = {
                    "spread_cost": direction * (touch - price) * size,
                    "depth_cost": direction * (walked - touch * size),
                    "extra_slippage_cost": direction * (adjusted - walked),
                    "fee_cost": fee,
                }
                need(all(c >= 0 for c in fill_costs.values()), "NEGATIVE_COST")
                need(
                    close(
                        sum(fill_costs.values()), direction * (amount - size * price)
                    ),
                    "FILL_COST_IDENTITY",
                )
                if kind == "BUY":
                    need(qty == 0 and cash >= amount, "BUY_INVENTORY")
                else:
                    need(qty == size, "SELL_INVENTORY")
                cash -= direction * amount
                qty += direction * size
                net_cash -= direction * amount
                for k, value in fill_costs.items():
                    costs[k] += value
                    total_costs[k] += value
                fills += 1
                last_fill = t
            elif kind == "GRID":
                t = row["time"]
                need(
                    type(t) is int and 0 < t < 2**53
                    and close(cash, dec(row["cash"]))
                    and qty == dec(row["base"]),
                    "GRID_LEDGER",
                )
                price = None if row["mid"] is None else dec(row["mid"])
                need(price is None or price > 0, "MARK_PRICE")
                mark(price)
                equity = cash + (qty * price if qty else ZERO)
                need(equity > 0, "EQUITY")
                if session_score:
                    peak = max(peak, equity)
                    worst = max(worst, peak - equity)
                if prior_grid is None:
                    need(qty == 0 and equity == initial and fills == 0, "INITIAL")
                    first_grid = t
                else:
                    need(
                        t - prior_grid == interval and len(timestamps) < MAX_ROWS,
                        "GRID_BOUND_OR_GAP",
                    )
                    change = equity - prior_equity
                    need(close(change, gross - sum(costs.values())), "BAR_LEDGER")
                    net = change / prior_equity
                    exact_net_returns.append(float(net))
                    net_u = quantize(net)
                    bar_cost = {k: quantize(v / prior_equity) for k, v in costs.items()}
                    gross_u = net_u + sum(bar_cost.values())
                    # Preserve integer identity; gross can differ by at most
                    # 2.5 fixed-point units from independently marked gross.
                    error = abs(Decimal(gross_u) - gross / prior_equity * SCALE)
                    need(error <= Decimal("2.500000000000000001"), "ROUNDING")
                    max_rounding_units = max(max_rounding_units, error)
                    need(
                        abs(net_u) <= SCALE // 4 and abs(gross_u) <= SCALE // 4
                        and all(0 <= v <= SCALE // 4 for v in bar_cost.values()),
                        "U2C_RANGE",
                    )
                    timestamps.append(t)
                    gross_units.append(gross_u)
                    net_returns.append(net_u / SCALE)
                    for k, v in bar_cost.items():
                        cost_units[k].append(v)
                prior_grid, prior_equity = t, equity
                gross = ZERO
                costs = dict.fromkeys(COSTS, ZERO)
            else:
                need(kind in ("SIGNAL", "EXIT_DECISION", "REJECT"), "TRACE_KIND")
        need(
            len(timestamps) >= 2 and qty == 0
            and report["unresolved_position"] is False
            and (last_fill is None or last_fill < prior_grid)
            and gross == 0 and not any(costs.values()),
            "FINAL_GRID_NOT_FLAT",
        )
        need(
            fills == report["entries"] + report["closed_roundtrips"]
            and report["entries"] == report["closed_roundtrips"]
            and close(cash, dec(report["final_cash_if_flat"]))
            and close(cash - initial, dec(report["realized_net_quote"]))
            and close(net_cash, cash - initial)
            and close(prior_equity, cash),
            "FINAL_RECONCILIATION",
        )
        result = {
            "grid_start_ms": first_grid,
            "grid_end_ms": prior_grid,
            "interval_ms": interval,
            "timestamps": timestamps,
            "gross_return_units": gross_units,
            "cost_return_units": cost_units,
            "net_returns": net_returns,
            "exact_net_returns": exact_net_returns,
            "total_quote_costs": {k: str(v) for k, v in total_costs.items()},
            "max_gross_quantization_error_units": str(max_rounding_units),
            "final_cash": str(cash),
            "fills": fills,
        }
        if session_score:
            result["session_score"] = session_units(initial, cash, worst) | {
                "fresh_grid_decisions": report["valid_decisions"],
            }
        return result


def execute(
    factory, product, policy=None, *, return_clock=LEGACY_CLOCK, entry_rule=None,
    session_score=False,
):
    """Run original strategy then original F7 witness on identical packet bytes."""
    hashes = []

    def packets():
        h = hashlib.sha256()
        total = 0
        for i, packet in enumerate(factory()):
            raw = canonical(packet)
            total += len(raw) + 1
            need(
                i < MAX_PACKETS and len(raw) <= MAX_PACKET_BYTES
                and total <= MAX_SOURCE_BYTES,
                "SOURCE_BOUND",
            )
            h.update(raw + b"\n")
            yield packet
        hashes.append(h.hexdigest())

    trace = BoundedTrace()
    report = project(packets(), product, policy, trace=trace, entry_rule=entry_rule)
    bars = attribute(
        trace, report, return_clock=return_clock, session_score=session_score
    )
    original, f7 = summarize(packets(), product, policy, entry_rule=entry_rule)
    need(len(hashes) == 2 and hashes[0] == hashes[1], "SOURCE_REPEAT_MISMATCH")
    need(original == report, "STRATEGY_REPORT_PARITY")
    need(
        f7["complete_regular_grid"] and f7["final_flat_cash_reconciled"]
        and f7["grid_start_ms"] == bars["grid_start_ms"]
        and f7["grid_end_ms"] == bars["grid_end_ms"]
        and f7["timestamps"] == bars["timestamps"]
        and f7["returns"] == bars["exact_net_returns"],
        "F7_GRID_PARITY",
    )
    with localcontext() as ctx:
        ctx.prec = 80
        need(
            all(close(dec(f7["totals"][k]), dec(bars["total_quote_costs"][k]))
                for k in COSTS),
            "F7_COST_PARITY",
        )
    return {
        "schema": "u2d_f7_execution_evidence_v1",
        "product": product,
        "canonical_packet_stream_sha256": hashes[0],
        "strategy_report_sha256": f7["strategy_report_sha256"],
        "policy_sha256": f7["policy_sha256"],
        "trace_sha256": hashlib.sha256(canonical(trace)).hexdigest(),
        "bars": bars,
        "return_unit_scale": SCALE,
        "return_clock": return_clock,
        "f7_accounting_parity": True,
        "actual_market_data_provenance_verified": False,
        "actual_fills_verified": False,
        "model_registered": False,
        "oos_approved": False,
        "research_admitted": False,
        "executable_alpha_verified": False,
        "orders_enabled": False,
    }
