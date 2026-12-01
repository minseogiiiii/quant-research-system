# Q299-D4 observed failure and D5 storage attribution (2026-12-01)

Gate status: FAIL_CLOSED. No five-hour run, canonical integration or orders.

## Exact evidence
Run 46609879702, source 8149d631a2f40c213ad57fcba4ba51486ce48b21. Independently verified SHA-256, ZIP inventory (receipt.json only), CRC, run/source identity.

| Runner | Artifact ID | SHA-256 | Status | Cycles |
|---|---|---|---|---|
| 1 | 15467766406 | 322a35a57fa44cf97a9d050957b615535cf1d3d0ef286f9c6a4d611f72b7d961 | PASS | 12/12 |
| 2 | 15467985752 | afcc44199a5a5bac76a9dddd170743fafb49f8964b795e9b6175b45f6ad7156a | PASS | 12/12 |
| 3 | 15468230318 | 1d395966187ecdf84d617b6c1aa14a787543273e6ae434fd15b33b9fe47bb808 | FAIL | 11/12 |

108 large-frame traces. Runner 3 secondary cycle 2: Q299D_CYCLE_AUDIT. 100ms maximum 5199983 bytes vs 9709696 required; 1s maximum 15690116 bytes, 173/368 message maxima, all 2802 cycle records and three large frames present. All 6 cycles completed. Memory passed (75853824 bytes drift vs 268435456 allowed). Other two runs passed memory.

| Sequence | Callback wall ns | Thread CPU us | Envelope to write ns | CPU us in same segment |
|---|---:|---:|---:|---:|
| 3067 | 126958002 | 43876 | 83729762 | 1379 |
| 3068 | 122055672 | 42843 | 79704908 | 1883 |
| 3069 | 128149561 | 37773 | 90862562 | 2137 |

Adjacent receiver gaps 127054007 ns and 122239329 ns, inter-callback gaps only 101574 and 182515 ns. The measured failed path is synchronous callback work between envelope completion and write start, not slow fixture scheduling between callbacks or large JSON parsing alone. That interval includes statfs, disk admission, chunk close/rename/directory fsync, manifest replacement, chunk open. Residual wall time does not prove which filesystem call or which OS/device mechanism caused it. No inferred pure device latency. No threshold reduction or relaxed sealing.

## D5 implementation
Branch remediation/q299d5-storage-attribution-20261201. Initial commit 8cf612d446add670b0d5fd2b2265fcd63e38f11c; lint normalization 591500b4ac8dd302623049e470d5ce51759b818c. Initial run 46693999163; latest 46694065381.
Measure 18 labeled storage operations, wall and thread CPU, exclusively in ephemeral synthetic checkout; preserve existing order, fsync, rename, disk capacity checks and original archive timestamps. Strict operation order, interval containment, sequence joins and bounded trace. Seven new tests, previous D2/D4/memory tests retained. Three runners; retain every receipt. Instrumented results are diagnostic only.

## Mitigation decision
Do not disable fsync, delay manifest durability without an explicit contract, change archived receive timestamps, enlarge chunk limits by fiat, or increase load thresholds merely to mask failure. If individual fsync/rename operations explain repeated slow windows, first establish deterministic controlled-stall evidence. Then prototype a separate bounded writer with FIFO ordered archive commits and fail-closed admission, compare against original bytes and independent replay, and exercise disk-full, partial-write, manifest failure, SIGTERM/SIGKILL, source gap, overflow, stale cursor and recovery paths. A queue cannot guarantee uninterrupted acceptance under arbitrary storage outage; hard byte/record/time bounds, explicit quarantine and no false continuity are necessary. Do not move a message into the observer before the existing append success contract. If statfs dominates, assess pre-reservation under an independently verified hard disk reserve rather than caching free-space values unsafely. If no specific storage operation explains the delay, further Linux scheduling/IO attribution is needed.

Canonical integration remains gated on unchanged-threshold uninstrumented qualification. Private token and missing frozen v34.1 still block complete unified regression.
