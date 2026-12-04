# P0-F3 checkpoint | 2026-12-04

Goal: trustworthy read-only BTC/ETH market state. Engineering parity does not establish long-duration stability or executable alpha.

## Verified baseline

- Canonical offline integration: [commit 2291b1c3 / run 47270392999](https://github.com/minseogiiiii/quant-research-system/actions/runs/47270392999), as recorded in the existing audit.
- P0-F1 public 180-second capture: [run 47271791037](https://github.com/minseogiiiii/quant-research-system/actions/runs/47271791037), as recorded in the existing audit.
- P0-F2: [run 47288856390](https://github.com/minseogiiiii/quant-research-system/actions/runs/47288856390), both offline and public-preflight jobs independently verified successful; pin ae7231ec7ab60986a2ea697a5882f920fe40b892.
- Offline F3 witness prerequisite: 3 new and 6 existing loopback contract tests passed. Four tests for a separate immutable historical archive skipped locally because the archive was absent. No live HTTP/SSE verdict.
- Tests saved at c3972f4666eb854963480fbe8bf83a6378abf89f; no change to capture logic, production settings, or main.

Reproduce from repository root:

```sh
export PYTHONPATH=btc_eth_terminal/backend:btc_eth_terminal/scripts
python -m unittest discover -s btc_eth_terminal/tests -p test_p0f3_versioned_wire_checkpoint.py -v
python -m unittest discover -s btc_eth_terminal/tests -p test_v36_1_version_pinned_state.py -v
```

## Resume and acceptance gates

1. Read the current remote tip of `development/p0f3-http-sse-parity-20261204` and check existing workflow runs before starting another. Port the offline checks only if not already covered. Keep the preceding Collector and Observer gates unchanged.
2. F3: attach a loopback-only witness to the existing versioned V36 routes. Join each SSE quote to HTTP `/api/v36/state` by exact (session, product, state version). Do not compare with `/snapshot` newest-state results or the dual router epoch-only cursor. For both products prove canonical payload equality and separately compare against the observer/independent replay at matched source checkpoints; HTTP and SSE serializing the same wrong state is not sufficient. Exercise wrong product/session, stale and stopped source, and an evicted cursor offline. Then run one bounded live public-feed diagnostic with existing F2 gates preserved; include explicit per-product coverage and no unexplained mismatch or missing comparison. Publish sanitized evidence, including exact SHA, run URL, counts, exclusions, lag, and hash; pin thresholds before the live run.
3. F4 after F3 passes: verify resource limits, stop/cleanup, and evidence retention with negative controls; only then run one actual 30-minute read-only integration trial. Compare source, observer, and gateway results.
4. Do not start either 5-hour trial, production collector replacement, main merge, or 24-hour deployment as part of this checkpoint. Q7/v34.1 original source remains a separate release blocker. No live orders.

After each stage: save commit SHA, exact commands or CI URL, tests and skips, measured metrics, evidence checksum when available, status (pass/fail/blocked), and a single next action. Keep failed evidence and do not bypass gates.
