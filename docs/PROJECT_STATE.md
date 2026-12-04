# Quant Research Terminal | project state

Last reviewed 2026-12-04. This is the durable control record, not a source or trading authorization. Before each work session, reconcile this file with the current remote branch, Actions results, artifacts, and other work. Recorded status never overrides evidence. Status vocabulary: PLANNED, IN_PROGRESS, TESTING, FAILED, BLOCKED, VERIFIED, INTEGRATED, APPROVED.

## Project state and validation ledger

| ID | Status | Reproducible evidence |
|---|---|---|
| P0-E5 | VERIFIED (offline scope) | `2291b1c38bf6e55b116f1d767d9ce132c78fab03`, Actions [47270392999](https://github.com/minseogiiiii/quant-research-system/actions/runs/47270392999), canonical branch `integration/u1k-canonical-candidate-20261203`. |
| P0-F1 | VERIFIED (bounded public capture) | [47271791037](https://github.com/minseogiiiii/quant-research-system/actions/runs/47271791037); predecessor receipt pinned in F3 workflow. |
| P0-F2 | VERIFIED (bounded observer) | [47288856390](https://github.com/minseogiiiii/quant-research-system/actions/runs/47288856390), `ae7231ec7ab60986a2ea697a5882f920fe40b892`, artifact 15818417933, API digest `9d03dbbf3e46a1680d4acf6670729e7966ceec99e6cf7a811ade4167149aa3ca`; no remaining raw capture in CI. |
| P0-F3/A2 | FAILED (offline lint only) | [47292558314](https://github.com/minseogiiiii/quant-research-system/actions/runs/47292558314) on `a1b4c0f07d477e2ae6d27e51ccabac6529c1919f`: SIM117; public job skipped, no artifact. |
| P0-F3/A3 | FAILED (offline wire fixture) | [47294465601](https://github.com/minseogiiiii/quant-research-system/actions/runs/47294465601) on `eaf314f614c1c39061d49afa8fe8e8fa9d67a249`; source guards unchanged. Local Ruff and Fincept blob verification passed. Initial /tmp reserve failed; on the larger workspace volume four F1 and three F3 negative tests passed. Two fixture paths still blocked by AF_UNIX creation under the Dot runner. Linux CI passed 12/13; the full gateway fixture failed, so public was skipped and no artifact was produced. |
| P0-F3/A4 | VERIFIED (bounded public/loopback only) | [47295500365](https://github.com/minseogiiiii/quant-research-system/actions/runs/47295500365) on `ecca62e98a70ebade8cb9245e60e8cea6549c361`. 14 offline tests + 4 subtests; actual 185.066685109s ready coverage, 8,682 messages and 176 BTC / 180 ETH matched states; both-product EOF revocation. Artifact 15822375061 digest `fb0d5ffb4ad32d1f781297afbf4e222ec8694ae279eb5b60f30db0a67eea1447` independently verified, ZIP CRC pass. Raw not retained. |
| P0-F4 | IN_PROGRESS | Offline policy implemented in `d9ed4a016e43b6caa12cbd0d755ee0aa611bc6c8` on `development/p0f4-offline-policy-20261204`; 7 new / 18 total targeted tests, Ruff and genuine F3 ZIP gate passed locally. Process witness and offline Linux workflow committed at `ca6363338ba9c7ea76570f1545cb5bd16fec335f`; 22 local tests (4 new OS subprocess tests) plus repository Ruff passed. [Offline Linux Actions 47302804739](https://github.com/minseogiiiii/quant-research-system/actions/runs/47302804739) passed: pinned F3 ZIP, actual host disk admission, Ruff and the network-disabled 22-test suite. No new aggregate artifact or live capture. Existing collector connected in fixture-only mode at `295dda8f99dc779cc228320d365595e7de028f71`; All 29 targeted tests (including the 7 collector integration/regression cases) and repository Ruff passed locally. Setup fault cleanup and public path refusal proved; [Linux integration run 47305117628](https://github.com/minseogiiiii/quant-research-system/actions/runs/47305117628) passed in job 144946032379, including the F3 artifact pin, actual disk preflight and network-isolated suite; no new artifact. Remaining: bind the process clock to readiness and audited seal byte counts, then prove segmented SSE parity. |
| LIVE-30M, ZERO-5H, RESILIENCE-5H, LIVE-24H | PLANNED / not approved by this checkpoint | Each has distinct evidence and operational authorization. Do not infer approval from a shorter run. |

## Roadmap and task queue

1. F3 (verified on A4; for future reruns): verify exact run and source identity, archive/observer parity, both products' HTTP/SSE version and publication coverage, post-EOF revocation, absence of skips in mandatory gates, artifact digest and flags. If failing, retain receipts and reproduce the minimal failure. No redundant run while an attempt is active.
2. F4 (next: CI result, collector integration and segmented SSE): reuse Q18/Q27/Q293, not a second collector. Freeze resource budgets, duration and readiness clock, bounded cleanup, quote/cursor revocation, failure isolation and proof retention. Validate offline with independent counter/digest and negative controls before any live 30-minute run. Existing 30-minute budget helpers imply a single cap of 1,620,000,000 B for archive and 1,260,000,000 B for ingress at 1,800 s; Q293 admission is a separate dual-collector reserve calculation, not automatic authorization for this candidate. F3's short-run SSE time, row and byte limits must not be silently reused or raised without a quantified F4 contract.
3. Data operations after short-run validation: one bounded 30-minute read-only run, then gated and distinct 5-hour tests, then 24-hour persistent Linux qualification with approved host. Keep historical admission and research reproducibility independent of synthetic and live monitors.
4. Select research by marginal value: first dependable point-in-time BTC/ETH datasets and independent replay, then an existing registry-backed execution/cost baseline, then hypothesis and forward validation, then workspace presentation. No expansion just to increase features.

## Decision log and rollback

- Fix the specific linter failure with equivalent context manager order and unchanged thresholds before investigating runtime. Revert the development commit if necessary; never rewrite canonical history.
- Status record lives on the dedicated `development/project-state` branch to avoid retriggering validation or touching canonical/main. Link future checkpoints by exact commit and run, record hashes when available and retain failures.
- Scope: no main merge, spending, existing archive mutation, account or secret changes, production promotion, or orders from this checkpoint. Scheduled development is bounded and periodic, not continuous compute.

## Blocker and risk register

- Q7 private original: prior retrieval failed HTTP 401. v34.1 original: separate retrieval/verification failure. R14: no independently accessible original evidence re-established in this session. Never rebuild, omit, or substitute an original to claim admission. If still needed, request access to the exact original or an authorized immutable artifact; never request tokens in chat.
- Local AF_UNIX restriction: rely on evidence from normal Linux Actions, not a mock proof or bypass.
- Live evidence produced by the short CI run is aggregate provenance, not archive retention or exchange attestation. Distinguish stable feeds, verified implementation, and strategy performance.

## Research registry pointer

Existing registry and portfolio engines are authoritative. The standalone momentum paper pilot [f7d2bd6](https://github.com/minseogiiiii/quant-research-system/tree/f7d2bd6de9c9eaefeac461a89166de945719fc35/btc_eth_terminal/strategy_paper) is a rejected exploratory result, not an engine to merge or a benchmark to tune against. Current state: **NO CONFIRMED EXECUTABLE ALPHA**.

## F3/A4 decision

A3 showed HTTP 200 for both version lookups, then a masked gateway-client failure. The F3 witness indexed an `execution_authorized` field on the versioned HTTP envelope that the existing v1 endpoint does not expose; the authority fields live on the pinned state. The local contract test exercises the actual versioned state builder and rejects drift in version, product, content, or execution flags. A4 checks the pinned state's authority fields explicitly and rejects any contradictory envelope flag, without changing gateway, collector, or thresholds. Client rejection diagnostics are bounded codes and no raw data. Revert A4 on the development branch to roll back; never reclassify the failed A3 as pass.
