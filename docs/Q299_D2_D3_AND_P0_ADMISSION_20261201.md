# Q299-D2 measurement and U1-I P0-only admission review (2026-12-01)

No live market capture, five-hour approval, main merge, or orders.

## Exact phase evidence

Run 46552758531, source dea6b8c8dfa2e6dc55e23dc83dc3b38a1e152a34, artifact 15441862685. Independently downloaded and verified ZIP SHA-256 ea8e8fe9ff9e34074434111c4b52a208736417ebb277b812ba9d13818285ea6c, one receipt.json, CRC valid. Status PASS, 12/12 source-cycles, 36 large frames, 141.863057 s, 1351 monitor samples, 67 HTTP checks, 8 clients with 141 frames each. Settled median RSS drift 80,723,968 bytes <= 268,435,456; peak sampled tree RSS 746,602,496 bytes. Minimum observed 100ms burst 10,399,968 bytes >= 9,709,696. Synthetic and instrumented only; no zero-gap or operational certification.

Across 36 frames, mean/max milliseconds: callback 57.148/67.467, JSON parse 22.603/34.897, envelope 24.291/27.681, envelope to write start 5.092/10.104, write 1.420/1.972, write to append return 3.717/4.756, offer to receive 0.012/0.039. Parse plus envelope 82.05625% of aggregate callback time. Maximum adjacent receive intervals 67.502 and 66.357 ms. These measurements identify the dominant costs, not the cause of the earlier failed cycle, which was not reproduced. Synchronous mock callbacks couple source offer timing and receiver work. Do not attribute to network, claim memory leak, change thresholds, or certify real-world throughput.

Local Node 22.16.0 exploratory comparison of original object JSON serialization vs manual envelope assembly using JSON.stringify(raw) showed byte parity on tested large synthetic record, empty string, escapes, Unicode and lone surrogate, but inconsistent speed across six alternating batches; no optimization adopted. This is a limited microbenchmark, not release evidence.

## Uninstrumented evidence gate

Run 46606857745, source a7b2c1fb0c8d054ea8443f8b390ef243cd50ad48, branch remediation/q299d3-uninstrumented-20261201. Three independent runner jobs, original P0 source and workload pinned, no instrumentation, fail-fast false. Require all 36 source-cycle checks and existing memory/observer/ledger gates; inspect each receipt and keep all failures. No selective rerun or threshold reduction. At this checkpoint all three jobs reached network-isolated synthetic stress; final results pending.

## All 36 P0-only paths: preliminary admission classification

This is path-level source review, not full compatibility validation or authorization to merge. Three operational implementation paths were previously reviewed in detail.

| Group | Paths | Proposed treatment |
|---|---|---|
| Operational implementation (3) | q292_failover_policy.py, q292_isolated_observer.py, q292_resilient_gateway.py | candidate inclusion with epoch/freshness/fault tests |
| C2 policy and runner (2) | q296_c2_policy.py, q296_c2_resilience.py | keep policy; runner explicitly permits a real 1800s pilot, never auto-run; five-hour CLI absent |
| Offline evidence and stress (4) | q297_p0_preflight.py, q298_capacity_stress.py, q299_dual_observer_stress.py, q299d_recurrent_burst.py | candidate offline harnesses; exact prior receipts and data required where specified |
| Profiling and formatter (2) | q299_phase_profile.py, u1_ast_format.py | synthetic worker profiling only; formatter historical tooling, not automatic mutation |
| Private fixture tooling (3) | .github/scripts/p0_fetch_v34.py, test_q297_p0_preflight.py, u1_restore_fixtures.py | require pins and private transport; review no overwrite contract; 401 and missing original remain blockers |
| Synthetic mocks (3) | q299_burst_mock.mjs, q299_prebuilt_burst_mock.mjs, q299d_recurrent_mock.mjs | preserve fixture-only guards and ephemeral checkout substitution |
| Test contracts (6) | test_p0_dual_wire_faults.py, test_p0_gateway_edges.py, test_q296_c2_policy.py, test_q298_capacity_stress.py, test_q299d_memory_contract.py, test_u1_standby_epoch_fence.py | preserve all 33 test methods (4+8+11+4+2+4) and run with required dependencies |
| Live workflow (1) | p0_recovery_qualification.yml | retain historic evidence, no automatic canonical trigger; contains live-b5 and live-c2-pilot jobs |
| Write-permission workflows (2) | u1_ast_format.yml, u1_guarded_lint.yml | exclude automatic mutation from canonical qualification |
| Read-only historical CI (10) | q297_p0_preflight.yml, q298_capacity_stress.yml, q299_dual_observer_stress.yml, q299a_profile.yml, q299c_prebuilt_burst.yml, q299d_recurrent_burst.yml, u1_candidate_regression.yml, u1_final_candidate.yml, u1_fixture_regression.yml, u1_remediation_targeted.yml | keep historic workflow provenance; port explicit read-only checks, do not blindly retarget old push or dispatch triggers; private-dependent jobs blocked |

Total 36 = 23 non-workflow + 13 workflow paths. This supplements the exact three-way inventory and 18-file conflict review. No canonical branch built before the uninstrumented evidence gate; source compatibility, full regression and real private fixtures remain pending.
