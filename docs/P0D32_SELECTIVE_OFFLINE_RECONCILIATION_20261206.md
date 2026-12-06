# P0-D32 / F6 selective offline reconciliation

2026-12-06 UTC. Local compatibility experiment, **not a release, merge proposal, approval, or live execution plan**.

## Exact inputs and selection

- Canonical base `2291b1c38bf6e55b116f1d767d9ce132c78fab03`.
- F6 generated-only study `2c9e72b930b0b884e33ec7f971f98c08e06e7f16`.
- D32 evidence/policy source `d72829432d201339c50bd88cc51fd33bcbea53fc`.
- F6: exact 14 non-.github changes from canonical, with these names pinned by their source blobs: `backend/{f6_liquidity_recovery,f6_timing_placebo,f7_pnl_attribution,u2d_f7_execution_evidence}.py`, `scripts/{f6_synthetic_pair_replay,f6_synthetic_paired_gate,f6_synthetic_study,stationary_index_paths}.py`, `tests/test_{f6_synthetic_pair_replay,f6_synthetic_paired_gate,f6_synthetic_study,f6_timing_placebo}.py` under `btc_eth_terminal/`, and the two F6 synthetic study/replay documents.
- D32: only `btc_eth_terminal/scripts/p0d32_{offline_policy,reviewed_evidence}.py` plus the two matching unittest modules. No receiver, scheduler, dispatcher, scope/approval descriptor, or workflow imported.
- The exact 18-path delta and every imported blob matched the two source commits. Local tree `c96fa7442ce2efb1cf2881503e01398562183eaf` has **unchanged** baseline .github contents, not an inert publishable tree. Before tests all .github files were removed from the disposable local copy (canonical itself contained 140 workflows, five older arm JSON paths, and two release-evidence inventory JSONs). No .github files remained; resulting local test-only tree `c10c8fa4c3cbc7392f84e52a114f82756d573276`. No remote, branch push, or ref change.

## Results

- Repository Ruff 0.15.22 PASS. Python with NumPy 2.2.6: 53 distinct tests, zero skips, all passed in 20.519 s. This reuses tests across candidate contexts, not 53 newly implemented tests.
- Run the four F6 modules above plus `test_u2d_f7_execution_evidence`, `test_f6_liquidity_recovery`, `test_f7_pnl_attribution`, `test_f7_cost_sensitivity` and both D32 modules with the standard terminal backend/script/test Python path. The local Python test process denied socket connect/send-to, DNS resolution and subprocess dispatch via an audit hook. This is not a claim of kernel-isolated CI for the combined copy. The independent D32 network-isolated evidence is [47627353147](https://github.com/minseogiiiii/quant-research-system/actions/runs/47627353147).
- Strict transport patch `25c14b1a5972d680db16f1899b429d813225bc37` does **not** apply cleanly to this base: canonical lacks the F4 diagnostics and producer-fixture files and the collector/mock hunks do not apply. No cherry-pick or forced application. Full-path strict transport still has independent development proof, not combined proof.
- The evidence contract proved that the exact offline artifact is pinned; it is not live readiness. NO CONFIRMED EXECUTABLE ALPHA. The original 30-minute stop's trigger remains unconfirmed.

## Next safe step

Do not promote either local tree. Map the minimal F4 strict transport dependencies and isolate them in a fixture-only testable unit instead of copying the entire collector or old activation chain. Test repeat open (no extra sends), send failure (no later subscriptions), single teardown, and unchanged legacy behavior before considering any integration branch or CI design. Separately, a future 30-minute diagnostic would require a native market-path enforcement witness and a new explicit execution authorization; neither is granted or created here. Rollback for this local experiment is discarding the scratch copy. The canonical and main refs were not changed.
