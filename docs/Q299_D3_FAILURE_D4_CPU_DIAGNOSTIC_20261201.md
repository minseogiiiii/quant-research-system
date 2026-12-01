# Q299-D3 outcome and D4 diagnostic plan (2026-12-01)

Status: FAIL_CLOSED. No canonical integration, market capture, five-hour approval, or order execution.

## Exact uninstrumented evidence

Run 46606857745, source a7b2c1fb0c8d054ea8443f8b390ef243cd50ad48. All three completed and all ZIPs independently downloaded. SHA-256 matched the API, one receipt.json per ZIP, CRC passed.

| Replica | Artifact ID | SHA-256 | Status | Source-cycles | Settled drift bytes |
|---|---|---|---|---|---:|
| 1 | 15466607001 | ffedf3adb06051b55de2a23fb8dddfd81650d2b6270817e42c19e4639315afee | PASS | 12/12 | 0 |
| 2 | 15465594567 | 12fa9b1ee094bf6f697bd87327579f0c1f85d9d84121d863917a7fad5fcb96e5 | FAIL | 11/12 | 67334144 |
| 3 | 15466502635 | 85ac190735ffc1cdbf1f00d454e9c1a44154bd0bba77a841b134d08651e7d664 | PASS | 12/12 | 78733312 |

35/36 source-cycles pass, 2/3 runner jobs pass. Replica 2 primary cycle 3 failed bytes_100ms only: 5199984 vs 9709696 required. The same cycle passed bytes_1s (15599952 vs 14596674), message counts (173/370 maxima), sequence count (2802) and three-large-record check. The other 11 cycles passed. All three runs completed six cycles, two independently replayed sealed prefixes, verified observer journals, and passed the 256 MiB settled memory drift contract. Replica 2 duration 151.716153 s vs 141.779653 and 142.003932 on successful replicas; this alone does not establish a cause.

Previous Q299-D run 46078235937 failed secondary cycle 2 with the same single-large-frame 100ms outcome. Failure is reproducible across source labels, not demonstrated to be a primary or secondary-specific defect. Exact failed-frame timing and CPU counters are absent from these receipts. The earlier D2 instrumented run passed, so it does not establish the failed-cycle root cause.

## D4 implementation

Branch remediation/q299d4-cpu-attribution-20261201, source 8149d631a2f40c213ad57fcba4ba51486ce48b21, run 46609879702. Three independent instrumented diagnostic runners. Uses the verified D2 probe and joins bounded per-frame CPU measurements with exact sealed archive sequence/receiver-time identities.

- Current Node thread CPU counters at eight phase boundaries; receive is retrospective and must not be assigned a post-parse CPU sample.
- Total process CPU per callback; may exceed wall time when other threads run.
- Voluntary/involuntary context switches, major/minor page faults.
- Exact adjacent receiver gaps and between-callback intervals.
- Strict schema, sequence, counter monotonicity and nonnegative counters.
- Six new tests, original D2 tests and memory contract retained.
- Fail closed if the Node thread CPU API is absent. Wall minus thread CPU is a residual, not a measurement of scheduler delay, GC pause or disk wait. GC not separately measured.
- Preserve all six-cycle observed archive windows and original limits. No production collector source changes; ephemeral patch only; no private secrets; network isolation.
- Each runner receipt must be retained even on failure. Results are diagnostic, not release evidence.

Decision rule: if an observed failed frame pair is CPU-dominated, benchmark a narrow parity-preserving optimization under independent identical conditions. If residual time dominates, instrument GC/scheduling/I/O more specifically; never infer a unique cause from residual alone. If no failure is captured, state that limitation and retain prior failure. No threshold reduction or success-only reruns. Requalify any adopted change on uninstrumented exact workloads before canonical integration. Private fixture authentication and missing v34.1 remain separate blockers.
