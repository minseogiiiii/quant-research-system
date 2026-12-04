# P0-F4 first offline policy gate

Status: offline policy implemented and tested. No 30-minute collection, integration with the capture process, production permission, or research admission.

## Exact predecessor and evidence

- F3 pass on ecca62e98a70ebade8cb9245e60e8cea6549c361, run 47295500365. Workflow offline: 14 passed and 4 subtests; public job success.
- Artifact 15822375061, SHA-256 fb0d5ffb4ad32d1f781297afbf4e222ec8694ae279eb5b60f30db0a67eea1447. Download independently verified against GitHub digest, ZIP entry and CRC. Audited exact run/SHA, both products, publication/version parity, archive and independent replay, plus EOF read-only revocation. Raw market feed deleted by CI; only aggregate evidence survives.
- 185.066685109s ready coverage, 8,682 messages. BTC 176 and ETH 180 matched versioned states, zero source gaps. Max state age 1,168 ms, tree RSS 235,155,456 B. Shutdown returns snapshot 503 and old-version/cursor 409 on both products.

## What changed

Artifact and pre-launch policy verifier only. Reuses Q293 raw/archive and disk calculation, the single-collector source preflight reserve, and Q18's seven windows (6x240s + 120s) under the unchanged 300s connection bound. Validates supplied monotonic monitor samples, ready duration, end bounds, RSS/disk ceilings, ingestion/archive caps and child cleanup summary. This is an offline rejection gate, not a sampler, proof that a real child was reaped, durable evidence retention, an actual recovery drill, an SSE orchestrator or a 30-minute launch authorization. No changes to any earlier workflow, collector or gateway.

Tests:
```sh
PYTHONPATH=btc_eth_terminal/backend:btc_eth_terminal/scripts:btc_eth_terminal/tests \
python -m unittest -v test_p0f4_offline_policy test_q296_c2_policy
PYTHONPATH=btc_eth_terminal/scripts python btc_eth_terminal/scripts/p0f4_offline_policy.py \
  --f3-artifact <downloaded-15822375061.zip> --disk-free-bytes 10000000000
```

18 local tests, including seven new tests (multiple adverse subcases), repository Ruff 0.15.22, and pinned F3 ZIP check passed. The CLI disk flag is a sample supplied to the planner, not a host measurement. No F4 Actions run in this checkpoint.

## Next integration

Build and test a bounded offline runner that obtains real OS sample data and observes process identity through termination; join live witness versions over the seven Q18 windows without treating reconnect offsets as exchange gaps. Wire incremental bounded ledgers and fail closed on missed samples or orphaned children. Require isolated synthetic stress and fault proof before enabling the one actual 30-minute diagnostic. Preserve F3 source thresholds and build transport limits for 30 minutes explicitly rather than inflating constants. Rollback by dropping/reverting this development-only patch. Never advance either 5-hour gate from these results.

## Process witness checkpoint

`p0f4_process_guard.py` samples the actual Linux process tree (Q293 RSS), monotonic clock and filesystem free space. It refuses an inherited process group, detects separate groups in a dedicated session, sends bounded TERM/KILL when needed, waits for the original child, and refuses a cleanup receipt if the dedicated session still has members. The sample digest covers ordered clock, RSS and disk samples. These are offline OS process tests, not an integration with the market collector. The witness attests only its dedicated session; it is not a general containment mechanism for workers which create a new session. It is not yet connected to the readiness and sealed-byte inputs.

Four real subprocess tests exercise clean exit with samples, forced kill after a rejected deadline, refusal to supervise an inherited session, and detection of a separate process group. The offline-only Linux workflow checks the predecessor receipt and runs tests with networking disabled; it has no market collection job. Next: use this guard in the existing capture path, validate the real fixture's process lifecycle and readiness clocks, then implement and verify the seven segmented gateway windows. Roll back by reverting this development-only commit; no previous workflow is changed.

## Existing collector hookup (offline fixture only)

The first guard-only Linux run, 47302804739 on
`ca6363338ba9c7ea76570f1545cb5bd16fec335f`, passed the exact F3 ZIP check,
host disk admission, Ruff and all 22 network-disabled tests. It produced
no new aggregate artifact.

The guarded path now reuses the current 15-second Node collector fixture
without creating a second collector. It verifies an actual final monitoring
sample and a reaped session before exposing the sample digest alongside the
existing independent archive witness. Separate tests inject an observer
startup failure after Popen and check that the session is empty, and verify
that enabling the guard without fixture mode is rejected before any work
directory or process is created. The unguarded F1 entry point retains its
original resource contract and its four regression tests. No 30-minute
validation is claimed. Remaining: join witness clocks and audited byte
counts for the full duration, implement segmented gateway evidence, then
perform offline qualification. Rollback: revert this isolated change;
the earlier guard-only job remains documented above.
