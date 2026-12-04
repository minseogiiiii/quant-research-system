# BTC/ETH strategy gate and paper runner

This isolated proof of concept is not a release, a portfolio recommendation, or an order router. It has no exchange credentials, live order module, or live switch. The terminal's Collector, Observer and UI are untouched.

## Decision design

- One BTC-USD or ETH-USD spot series per CSV and SQLite ledger. No leverage or shorts. Each entry commits at most 10% of starting simulated capital, including costs. No portfolio-level risk aggregation across ledgers yet.
- Choose one of three momentum lookbacks on the first half only. Freeze that choice and require both later chronological blocks to pass. Compare net return against cash and 10%-budget buy-and-hold; stress all modeled costs at 2x; require at least four round trips in each out-of-sample block. Use a fixed exit on the last bar's open for evaluation only.
- Signal uses earlier closed bars; simulated execution uses the next bar open. Fee, half the assumed bid–ask spread and slippage are charged on each simulated side. Stops use simulated liquidation equity. At 2% peak-to-trough drawdown, stop new entries and exit an existing position at the next available bar open (or that open if it first reveals the breach). This is a stop trigger, not a guaranteed loss ceiling or an intrabar barrier.
- Paper execution recomputes the original receipt, only processes appended bars, persists state plus fills in one SQLite transaction, and rejects gap, duplicates, revised inputs and mismatched qualification. In watch mode, keep it running against an atomically published append-only CSV of finalized bars, with timestamps representing bar *open* in Unix seconds. It simulates the just-closed bar's opening fill after the fact; it does not prove executable timing or depth. Watch is local, not a deployed service. Touch the nominated STOP file to stop. There is no live feed producer in this module.

## Run

From this directory, Python 3.12, standard library only:

```sh
python -m unittest -v
python paper_strategy_gate.py qualify sample.csv --bar-seconds 3600 --fee-bps 40 --spread-bps 2 --slip-bps 5 > gate.json
# Only if qualification returns exit 0 and paper is wanted:
python paper_strategy_gate.py paper append_only.csv gate.json ledger.sqlite --watch-seconds 30 --stop-file STOP
```

CSV header: `ts,product,open,close`. The paper CSV must start with the exact qualification history. Qualification exits 2 for rejection, 1 for input/errors, 0 only for paper eligibility. Numeric costs shown are pilot assumptions, not a Coinbase fee quote. If the source archive is revised, the paper runner stops rather than repairing history silently. Do not treat a passing receipt based on synthetic data as permission to trade.

## Market pilot and next gate

`extract.py` fetches the fixed pilot from Coinbase Exchange's public candle endpoints and checks every expected hourly timestamp. Run it before reproducing the example with BTC-USD.csv and ETH-USD.csv. `market_pilot_receipt.json` saves the request URLs, raw response hashes, normalized dataset hashes and full qualification output. Data: 2025-10-01 through 2025-10-14 UTC inclusive, 336 bars per product. Both products rejected; the programs did not create ledgers for those reports. BTC selected the 12-bar lookback but netted -0.8002% and -0.4474% of starting simulated capital in the two holdouts under normal costs. ETH had no window eligible on training. This is evidence against this small pilot, not a claim about all BTC or ETH strategies. No optimization was rerun after seeing these holdouts.

Next: freeze a longer untouched evaluation window and use terminal-verified data with actual bid/ask and size. Build a public-feed forward paper adapter with stale-data handling, executable quote timestamps, portfolio-wide risk and an independently reconcilable ledger. Before any live work: demand stable OOS performance across multiple regimes with observed costs, paper/restart/error evidence, a separate isolated adapter, and an explicit capital/loss/permission decision. Do not promote a failing strategy or lower thresholds after the fact.
