# U1-I conflict review addendum (2026-11-30 EST)

Compared the exact U1 head 0dd28ff425095919fb0fa11639b37330e3647b74 against the exact P0 head d4c787872a96b6d2a4b0fbd71611543df5755ffa using content-level line comparisons. This is review evidence, not a merge or runtime approval. The 18 divergent paths from the prior 3-way audit are now individually reviewed.

| Path (relative to btc_eth_terminal unless noted) | Observed difference | Proposed disposition, conditional on exact tests |
|---|---|---|
| backend/f7_pnl_attribution.py | Adjacent grid pairs: full left sequence with strict=False vs explicit sliced left with strict=True | Prefer explicit pair contract; verify empty/singleton/multi-point grids |
| scripts/f2_research_contract.py | Same adjacent-timestamp pattern | Prefer explicit pair contract; verify chronological edge cases |
| scripts/h10_feature_cache.py | Closure default horizon becomes keyword-only | Preserve capture semantics, verify all callers |
| scripts/h10_real_cache_gate.py | Keyword-only captured policy/signals; execution projector renamed | Verify call signature and exact real-cache parity |
| scripts/h4_cross_session_catalog.py | SQL literal whitespace and adjacent pair contract | Preserve predicate semantics, test empty/overlap/contiguous sessions |
| scripts/h5_experiment_registry.py | SQL string concatenation formatting for append-only triggers | Preserve UPDATE/DELETE rejection and database hash behavior |
| scripts/h5_fincept_robustness.py | Adjacent edge pair contract | Verify bucket boundary and sparse input behavior |
| scripts/h9_real_portfolio_gate.py | Keyword-only captured signals | Verify projector call contract and portfolio parity |
| scripts/q292_dual_gateway.py | P0 synthetic fault argument and child env propagation | Preserve P0 fault admission, verify real mode rejects injection |
| scripts/q293_b4_diagnostics.py | P0 adds RETIRED_SOURCE_EPOCH_REJECTED | Preserve explicit diagnostic reason |
| scripts/verify_fincept_vendor.py | U1 filesystem and symlink checks; P0 tracked inventory gate | Combine protections, preserve U1 callable verify API and test exact inventory |
| tests/q292_dual_source_mock.mjs | P0 synthetic duplicate/sequence/heartbeat injection | Preserve P0 fixture and negative tests |
| tests/test_f2_research_contract.py | Deferred imports after path setup vs documented E402 exception | Prefer existing tested U1 pattern or prove equivalence before adopting P0 |
| tests/test_f4_depth_buckets.py | Parenthesized with-context syntax | Preserve both assertions and mock inputs |
| tests/test_f4_order_flow.py | Parenthesized with-context syntax | Preserve both assertions and mock inputs |
| tests/test_f5_predictive_diagnostics.py | P0 adds two unequal-length correlation negative cases | Preserve both tests; do not weaken validation |
| tests/test_fincept_qualification.py | Docstring formatting only | Either, keep exact assertions |
| pyproject.toml (root) | U1 excludes vendor directory vs P0 explicit six upstream files | Preserve first-party lint and exact immutable upstream blob gate; test untracked and additional files |

P0-only operational paths reviewed in the preceding execution: q292_failover_policy.py adds nonnegative receiver age and confirmed source set; q292_isolated_observer.py passes fault settings only for synthetic workers; q292_resilient_gateway.py fences retired epochs, rechecks freshness after sequential IPC, and suppresses unconfirmed standby coverage. These behaviors are necessary candidates for integration, not approved yet.

Canonical integration should be based on the latest U1-H4 diagnostic branch only after exact source checks. Import the necessary P0 implementation and tests, not all old workflow triggers. Explicitly review each of the 36 P0-only paths. Maintain the 97 identical changes, preserve U1-only test evidence, and re-run source, vendor, fixture, frontend and fault contracts. No live capture or main merge.

Q299-D2 instrumentation is separately maintained on remediation/q299d2-phase-attribution-20261130. Its output is diagnostic only. The most recent instrumented CI source at this checkpoint is dea6b8c8dfa2e6dc55e23dc83dc3b38a1e152a34; run 46552758531. Do not merge the temporary instrumentation into production collector source.
