# Q299-D5/D6 independently verified evidence

## D5: source-pinned diagnostic, not a repair

Run 46700512334, source 45d133bfa6ff321670bb1adf2563f727ac86eb22. Prior 46693999163, 46694065381, and 46694257047 failed at lint; final source fixes E501 without changing runtime gates. Final run's preflight passed 20 tests (4 subtests) and isolated preflight 22 tests (4 subtests), as seen in runner 1 logs. All three receipts independently downloaded and SHA-256 matched, ZIP inventory receipt.json only, CRC valid.

| Runner | Artifact | SHA-256 | Status |
|---|---|---|---|
| 1 | 15515382194 | 53477579382b4943488e8e1a3ac81f1c25f8e0af787781aedc52f9292f2f240d | FAIL, Q299D_DEGRADATION, 1/6 cycles |
| 2 | 15517426414 | e6682cde32051749e2085ffedadd90f911941e8745bebb6e69123f79ba28406f | PASS, 12/12 source-cycles |
| 3 | 15516331507 | 62351e9637d6104396411b3fbe7a769e52164badfcd8b3c92e6d4d1a6abc34d5 | PASS, 12/12 source-cycles |

Runner 1 first degraded at 30.082221 s, QUARANTINED, generation 1, both diagnostic labels READY, both attempts 1, max public state age 2976 ms. No archive/phase traces survived in final receipt, so no specific filesystem call can be blamed for this failure. The two successful runs have 72 large-frame operation traces: chunk fsync mean 2.307 ms/max 5.089 ms, manifest serialize mean 1.288/max 5.846 ms, statfs mean .022/max .107 ms. Successful windows cannot establish failed-window syscall attribution. D4's measured synchronous storage interval remains the best evidence for the recurring 100ms deficit.

## D6: independent writer prototype

Run 46701004856, source 6bff8544a883fe0fdf2f8e2990f0ba6ced77d1ed. All three jobs passed pinned production-source checks, Node syntax and network-isolated real-filesystem tests. Downloaded all three TAP ZIPs, SHA-256 matched, tests.tap only, CRC valid; exactly 12 ok results per file, zero not ok or skips.

| Runner | Artifact | SHA-256 | Tests | TAP duration ms |
|---|---|---|---:|---:|
| 1 | 15515407241 | 262ab5d6c695b24c5daf605969df547877d4a004401ec7655ac593e006e61ec2 | 12/12 | 1460.030058 |
| 2 | 15517566113 | a48d7ca0212105ff34415ddadc2a6375859058610ae9e83444fbc4d32f849d0d | 12/12 | 1306.441483 |
| 3 | 15515821779 | 6f3442e42be266515f6b000b1b91d479259fd106b4586c7f8fff7904e175d201 | 12/12 | 1288.464582 |

36 test executions, 12 distinct test cases. Three large synthetic envelope records, each about 5.2 MB, actual storage worker stall via Atomics gate. The receiver accepted third record while second was deliberately blocked in storage, and the appended/sealed watermarks did not advance prematurely. Byte-exact ordered archives and SHA-256 checked after release. Other tests cover record/byte cap, sequence gap, actual statfs reserve rejection, injected partial write, fsync/manifest failure preserving prior sealed prefix, worker exit, pending timeout, bad raw hash, synthetic-only restriction. These are controlled tests, not an observed 100ms rate result, device power-loss test, or live market qualification.

## Decision

Prefer D6 architectural separation rather than further untargeted retries or disabling fsync. The D6 manifest is a distinct synthetic-only schema; v20 collector and replay/observer contracts are unchanged. Pending byte cap counts transferred payloads, not all runtime RSS; timer is event-loop scheduled, not a strict real-time deadline. Before adaptation, require deadline checks on admission/ack, monotonic receiver timestamp and archive schema validation, and deterministic stale-ack/duplicate-ack tests. For integration, use an explicitly synthetic v20-compatible candidate preserving original record/manifest fields, separate accepted and appended sequence watermarks, source epoch fencing, bounded pending queue and ordered observation after append. Run existing independent replay, HTTP/SSE, B5 fault and original Q299 recurrent test unchanged. Require all original gates and three independent uninstrumented replicas (36/36 source-cycles), no selection of successes. No production promotion, no main merge, no five-hour run, no live orders. Private Q7 token and original v34 fixture remain separate blockers.
