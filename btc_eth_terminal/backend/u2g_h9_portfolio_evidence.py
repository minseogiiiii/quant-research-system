"""Independent per-bar shared-cash H9 accounting, hypothetical fills only."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from decimal import Decimal, localcontext

from f6_liquidity_recovery import digest
from f7_pnl_attribution import COSTS, close
from h3_momentum_horizons import POLICY
from h5_experiment_registry import canonical
from h9_portfolio import simulate
from u2b_model_evidence import PRE_PACKET_LEFT_CLOSED
from u2c_result_evidence import MAX_ROWS, SCALE
from u2d_f7_execution_evidence import (
    MAX_PACKET_BYTES,
    MAX_PACKETS,
    MAX_SOURCE_BYTES,
    dec,
    quantize,
)

ZERO = Decimal(0)
MAX_TRACE = 50_000
MAX_SCENARIOS = 16
PRODUCTS = {"BTC-USD", "ETH-USD"}


def need(ok, reason):
    if not ok:
        raise ValueError("U2G_" + reason)


def account(trace, report, interval):
    """Cross-check the original report and retain explicitly ineligible scenarios."""
    with localcontext() as ctx:
        ctx.prec = 80
        initial = dec(report["initial_cash"])
        cash = initial
        positions = {}
        marks = {}
        event_log = []
        gross = ZERO
        realized = ZERO
        costs = dict.fromkeys(COSTS, ZERO)
        totals = dict.fromkeys(COSTS, ZERO)
        times, gross_units, net_returns = [], [], []
        cost_units = {k: [] for k in COSTS}
        first = last = previous_equity = None
        peak = initial
        dd = ZERO
        missing = grids = entries = exits = 0
        last_seq = -1
        last_fill = None
        gap = False
        max_error = ZERO

        def mark(product, price):
            nonlocal gross
            if product in positions:
                gross += positions[product][1] * (price - marks[product])
            marks[product] = price

        for row in trace:
            t = row["time"]
            need(type(t) is int and 0 < t < 2**53, "TIME")
            if row["kind"] == "FILL":
                need(
                    last is not None and last <= t < last + interval
                    and (last_fill is None or t >= last_fill)
                    and type(row["sequence"]) is int
                    and row["sequence"] >= last_seq
                    and row["sequence"] > row["intent_sequence"]
                    and t >= row["target_ms"],
                    "FILL_CLOCK",
                )
                p, side, q = row["product"], row["side"], row["quote"]
                need(
                    p in PRODUCTS and side in ("BUY", "SELL")
                    and q["status"] == "INDICATIVE_FULL_DEPTH_QUOTE",
                    "QUOTE",
                )
                sign = 1 if side == "BUY" else -1
                size, price, touch, walked, adjusted, fee, amount = (
                    dec(q[k]) for k in (
                        "requested_base", "mid", "touch", "gross_quote",
                        "adverse_adjusted_quote", "assumed_fee_quote", "all_in_quote",
                    )
                )
                need(
                    min(size, price, touch, walked, adjusted, amount) > 0
                    and fee >= 0 and close(amount, adjusted + sign * fee),
                    "CASHFLOW",
                )
                mark(p, price)
                values = {
                    "spread_cost": sign * (touch - price) * size,
                    "depth_cost": sign * (walked - touch * size),
                    "extra_slippage_cost": sign * (adjusted - walked),
                    "fee_cost": fee,
                }
                need(
                    all(v >= 0 for v in values.values())
                    and close(sum(values.values()), sign * (amount - price * size)),
                    "COST_IDENTITY",
                )
                if side == "BUY":
                    need(p not in positions and cash >= amount, "BUY")
                    positions[p] = (amount, size)
                    entries += 1
                else:
                    need(p in positions and positions[p][1] == size, "SELL")
                    realized += amount - positions.pop(p)[0]
                    marks.pop(p)
                    exits += 1
                cash -= sign * amount
                for k, v in values.items():
                    costs[k] += v
                    totals[k] += v
                event_log.append((side, p, format(amount, "f"), format(size, "f")))
                last_seq, last_fill = row["sequence"], t
            elif row["kind"] == "GRID":
                grids += 1
                need(grids <= MAX_ROWS + 1, "GRID_BOUND")
                need(last is None or t - last == interval, "GRID_GAP")
                need(last_fill is None or last_fill < t, "MARK_AFTER_BOUNDARY_FILL")
                if first is None:
                    first = t
                last = t
                if row["equity"] is None:
                    missing += 1
                    gap = True
                    continue
                need(
                    set(row["mids"]) == set(positions) == set(row["quantities"])
                    and close(cash, dec(row["cash"]))
                    and all(dec(row["quantities"][p]) == q
                            for p, (_, q) in positions.items()),
                    "GRID_LEDGER",
                )
                for p, text in row["mids"].items():
                    price = dec(text)
                    need(price > 0, "MARK")
                    mark(p, price)
                equity = cash + sum(q * marks[p] for p, (_, q) in positions.items())
                need(equity > 0 and close(equity, dec(row["equity"])), "EQUITY")
                peak = max(peak, equity)
                dd = max(dd, 1 - equity / peak)
                if previous_equity is None:
                    need(not positions and cash == initial and not event_log, "INITIAL")
                elif not gap:
                    change = equity - previous_equity
                    need(close(change, gross - sum(costs.values())), "BAR_IDENTITY")
                    net_u = quantize(change / previous_equity)
                    bar = {k: quantize(v / previous_equity) for k, v in costs.items()}
                    gross_u = net_u + sum(bar.values())
                    error = abs(Decimal(gross_u) - gross / previous_equity * SCALE)
                    max_error = max(max_error, error)
                    need(
                        error <= Decimal("2.500000000000000001")
                        and abs(net_u) <= SCALE // 4 and abs(gross_u) <= SCALE // 4
                        and all(0 <= v <= SCALE // 4 for v in bar.values()),
                        "ROUNDING_OR_RANGE",
                    )
                    times.append(t)
                    net_returns.append(net_u / SCALE)
                    gross_units.append(gross_u)
                    for k, v in bar.items():
                        cost_units[k].append(v)
                previous_equity = equity
                gross = ZERO
                costs = dict.fromkeys(COSTS, ZERO)
            else:
                raise ValueError("U2G_TRACE_KIND")
        need(
            digest(event_log) == report["event_digest"]
            and entries == report["counts"]["entries"]
            and exits == report["counts"]["exits"]
            and grids == report["grid_points"]
            and missing == report["missing_equity_points"]
            and sorted(positions) == report["unresolved_products"]
            and close(cash, dec(report["ending_cash"]))
            and close(realized, dec(report["realized_net_quote"])),
            "REPORT_PARITY",
        )
        if not missing and grids:
            need(
                close(previous_equity, dec(report["last_observed_grid_equity"]))
                and close(dd, dec(report["grid_max_drawdown"])),
                "MARK_PARITY",
            )
        reason = (
            "UNRESOLVED_POSITION" if positions else
            "MISSING_EQUITY" if missing else
            "TRAILING_FILL" if last_fill is not None and last_fill >= last else
            "INSUFFICIENT_GRID" if len(times) < 2 else None
        )
        base = {
            "horizon_ms": report["horizon_ms"], "cohort": report["cohort"],
            "status": "INELIGIBLE" if reason else "ACCOUNTING_VERIFIED",
            "reason": reason,
            "event_digest": report["event_digest"],
            "trace_sha256": hashlib.sha256(canonical(trace)).hexdigest(),
            "report_cash_inventory_parity": True,
            "return_clock": PRE_PACKET_LEFT_CLOSED,
            "return_unit_scale": SCALE,
            "bars": None,
        }
        if reason:
            return base
        need(
            close(cash, initial + realized) and close(previous_equity, cash)
            and close(cash / initial - 1, dec(report["final_flat_return"]))
            and not any(costs.values()) and gross == 0,
            "FINAL_RECONCILIATION",
        )
        base["bars"] = {
            "grid_start_ms": first, "grid_end_ms": last, "interval_ms": interval,
            "timestamps": times, "gross_return_units": gross_units,
            "cost_return_units": cost_units, "net_returns": net_returns,
            "total_quote_costs": {k: format(v, "f") for k, v in totals.items()},
            "max_gross_quantization_error_units": str(max_error),
            "final_cash": format(cash, "f"),
        }
        return base


def execute(factory, signals, policy=None, **kwargs):
    """No best-scenario selection; compare traced and untraced exact H9 outputs."""
    p = POLICY if policy is None else policy
    interval = p["grid_ms"]
    horizons = p["horizons_ms"]
    need(
        type(interval) is int and 100 <= interval <= 60_000
        and type(horizons) is list and 0 < len(horizons) * 2 <= MAX_SCENARIOS
        and all(type(h) is int and h > 0 for h in horizons)
        and len(set(horizons)) == len(horizons),
        "POLICY_BOUND",
    )
    hashes = []

    def packets():
        h = hashlib.sha256()
        total = 0
        first = None
        for i, packet in enumerate(factory()):
            raw = canonical(packet)
            total += len(raw) + 1
            t = packet[1]
            need(type(t) is int and 0 < t < 2**53, "SOURCE_TIME")
            if first is None:
                first = t
            need(
                i < MAX_PACKETS and len(raw) <= MAX_PACKET_BYTES
                and total <= MAX_SOURCE_BYTES
                and 0 <= t - first <= MAX_ROWS * interval,
                "SOURCE_BOUND",
            )
            h.update(raw + b"\n")
            yield packet
        hashes.append(h.hexdigest())

    traces = defaultdict(list)
    n = 0

    def sink(key, row):
        nonlocal n
        n += 1
        need(n <= MAX_TRACE, "TRACE_BOUND")
        traces[key].append(row)

    report = simulate(packets(), signals, p, trace_sink=sink, **kwargs)
    original = simulate(packets(), signals, p, **kwargs)
    need(len(hashes) == 2 and hashes[0] == hashes[1], "SOURCE_REPEAT_MISMATCH")
    need(original == report, "ORIGINAL_H9_PARITY")
    results = []
    for row in report["portfolios"]:
        key = (row["horizon_ms"], row["cohort"] == "momentum_micro_filter")
        results.append(account(traces[key], row, interval))
    need(len(results) == len(horizons) * 2, "SCENARIO_INVENTORY")
    return {
        "schema": "u2g_h9_portfolio_evidence_v1",
        "canonical_packet_stream_sha256": hashes[0],
        "original_report_sha256": digest(report),
        "policy_sha256": report["policy_sha256"],
        "scenarios": results,
        "original_h9_parity": True,
        "capital_shared_across_products": True,
        "capital_shared_across_scenarios": False,
        "selection_performed": False,
        "actual_market_data_provenance_verified": False,
        "actual_fills_verified": False,
        "research_admitted": False,
        "oos_approved": False,
        "executable_alpha_verified": False,
        "orders_enabled": False,
    }
