# D7 verified synthetic v20 archive contract evidence (2026-12-01)

Exact CI run 46707251047, tested source d37eb088f213dbfef16fd9e35935d1a636bae43a. All three jobs completed successfully. Pinned original production Collector, backend, q293 scanner/diagnostics, observer/gateway and recurrent workload unchanged. Ruff passed. Real filesystem tests ran in network-isolated runner namespace.

| Runner | Artifact | SHA-256 | Node tests | Duration ms |
|---|---|---|---:|---:|
| 1 | 15519341352 | 8e2645afe3f9992372415b0fb0212ff30f9999627dfec9857043b0bc513efc3d | 23/23 | 1562.786205 |
| 2 | 15520130857 | b42d53bbe4c2e357f9f28bff381524f7aeed64442620a61bc907d2b66ddb8911 | 23/23 | 1556.487503 |
| 3 | 15519321439 | 0241db36743a1f6b963288f26b2920b7762f9e2e6fe9f5f116e20ab6a1c1d481 | 23/23 | 1362.693673 |

Independently downloaded all three ZIPs; exact SHA-256 match, CRC passed, inventory tests.tap and replay.json only, zero failed/skipped. 69/69 Node test executions (12 prior D6 + 11 new D7 per runner); additionally all three independent replay contracts passed and replay JSON objects were identical.

Per runner: 3 sealed chunks, 5 records, 15,600,828 bytes, zero unsealed entries, one heartbeat, both BTC/ETH books initialized and updated. Exact returned ACK bytes hashed against sealed file lines; metadata corruption (raw_text_bytes) rejected by unchanged q293 scanner.

- Manifest SHA-256: 018bc2f173c1b9e8e0545f9347525d46841c40f8f308e9eaa955289c05269992
- BTC book SHA-256: 657c10298297d504d6081c6f511cf7e56a269ef3a30b5fd87a3dbaa38d15e1cb
- ETH book SHA-256: c40d253b3e2ebefefa2bb432703052286e2e43396a371f9fe7cc16a3de6b62ac

Single synthetic epoch only. Observation hook tested in process; actual Observer IPC, HTTP/SSE, complete v20 session/reconnect lifecycle, actual collector byte parity under original recurrent workload, multi-epoch fencing, and B5 fault matrix not yet integrated. Manifest is intentionally synthetic-invalid; no zero-gap, complete epoch, research admission, or five-hour approval. D7 envelope caps currently narrower than full v20 maximum; actual integration must explicitly resolve size/queue contracts and preserve original raw/JSONL budget, manifest semantics, and timing. D7 failure callback must fence actual Observer/TAP immediately on integration; append is not a durable seal. The 69 tests are not the 36 source-cycle qualification. No main change, market capture, or order activation.

Next gate: synthetic-only adapter of actual receiver accepted state vs committed state, exact original archive fields, ordered TAP after append, deadline/fault fence, session/epoch isolation and verified shutdown. Reuse existing Observer/replay rather than changing their acceptance criteria; then B5 and original Q299-D uninstrumented replicas. Private Q7 authentication and missing original v34.1 remain separate release blockers.
