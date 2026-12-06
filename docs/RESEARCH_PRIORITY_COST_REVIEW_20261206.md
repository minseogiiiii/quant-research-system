# Research first: cost attribution checkpoint

Owner requested autonomous follow-through on practical research value, with the shortest allowed recurring check. Shift from the D32 collector to decision-quality research on December 6. No new source, market connection, account access, orders, fee quote, paid data or independent holdout opened. The 30-minute incident cause remains unconfirmed; collector development stays parked unless it is shown to be the binding constraint on a defined study.

## R0-COST: rejected momentum pilot, saved public aggregate only

Pinned existing `f7d2bd6de9c9eaefeac461a89166de945719fc35`, [market pilot receipt](https://github.com/minseogiiiii/quant-research-system/blob/f7d2bd6de9c9eaefeac461a89166de945719fc35/btc_eth_terminal/strategy_paper/market_pilot_receipt.json) and paper runner (initial simulated capital $10,000). The existing receipt is historical evidence; source attestation remains `CALLER_SUPPLIED_NOT_ATTESTED`. No candle bytes were reopened or refetched; the arithmetic below is reproducible from saved aggregate values, not a re-run of the historical folds. Seven checkout unit tests passed without fetching data.

| BTC later evaluation block / modeled cost | Same-fill pre-cost contribution (%) | Deducted costs (percentage points) | Net return (%) |
|---|---:|---:|---:|
| 1 / normal | -0.251846 | 0.548314 | -0.800160 |
| 2 / normal | +0.102512 | 0.549944 | -0.447431 |
| 1 / double-cost path | -0.250699 | 1.091629 | -1.342328 |
| 2 / double-cost path | +0.102045 | 1.094875 | -0.992829 |

Each row adds `100 * reported_cost / initial_capital` to that row's saved net percentage; this is an attribution on realized simulated fills in that scenario. It is not a new zero-cost backtest: different costs could change sized fills and stop behavior. First BTC block fails even before these costs; second has a small positive gross proxy wiped out by costs. ETH never passed the training gate and had no eligible evaluated blocks. Keep both rejected; do not retune parameters or expand the historical backtest on these observed blocks.

## F6: reproduce the existing synthetic accounting, no market conclusion

Exact `2c9e72b930b0b884e33ec7f971f98c08e06e7f16` / pinned NumPy 2.2.6. Ran the existing full generated 30-day rejection and paired tests: 11 passed. Separate first generated day check on the same frozen timing, cash baseline and timing placebo found zero pre-cost mid-price move by construction. BTC F6 base net -$0.022400 per $10,000 starting capital: spread $0.020000, fee $0.002000, extra slippage $0.000400, depth $0. ETH base net -$0.22400004, spread $0.200000, fee $0.02000004, extra slippage $0.004000, depth $0. Adverse net -$0.02480002 BTC / -$0.24800016 ETH. F6 loses less than the timing placebo on this one generated case while trading much less (2 fills vs 88 or 76). That is not evidence of signal quality. Missing exit is inconclusive, never a zero-cost/no-trade win. No strategy change, fresh market finding or research promotion. **NO CONFIRMED EXECUTABLE ALPHA.**

## Next consequential step and stop condition

Audit authorized **catalog metadata only** from prior records against the [frozen provisional F6 data contract](https://github.com/minseogiiiii/quant-research-system/blob/bc8d59fef298134e50914d17e39f88a81786498d/docs/F6_PROSPECTIVE_FALSIFICATION_DRAFT_20261204.md): both products, complete same-epoch 15:00–15:30 UTC windows, 10 calibration dates, one gap date, then 30 predeclared blind dates, verified arrival/book-availability timing and cost/latency inputs. Do not open any blind source, qualify any inspected pilot as unseen, loosen sample requirements, or buy/collect data. If no eligible independent coverage is evidenced, state the exact missing date/coverage evidence and stop recurring work on F6 rather than building new synthetic features. Compare acquiring a verified historical order-book dataset versus resuming own collection only after the need is quantified, without querying paid data or launching capture unapproved. Reconcile the last already-completed collector CI evidence once without re-running it; this does not reopen collector development.
