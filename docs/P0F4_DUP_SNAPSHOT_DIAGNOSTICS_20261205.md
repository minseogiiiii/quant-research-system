# F4 30-minute retry: duplicate snapshot qualification

Attempt [47490872100](https://github.com/minseogiiiii/quant-research-system/actions/runs/47490872100),
job 145583061084, terminated without qualifying. The failure receipt in
artifact 15920564747 independently matched ZIP SHA-256
`f58fe8fe78502be37b95eba97e499dd0723c1c83e0dd8a3a582b503b0ddf0b0d`.
Its receiver monitor found `P0F2_SOURCE_GAP`; the finished producer manifest
reported `P0F4_FIRST_SOURCE_FAULT` and `DUP_SNAPSHOT`. Job logs contain seven
successful SSE opens per product and 1,551 BTC / 1,579 ETH successful HTTP state
requests, over 1,687.954 seconds from first to last such request. They do not
establish sealed archive, full-duration or three-way parity evidence. The
artifact lacks the private collector forensic sub-record and does not prove
whether it was another snapshot after a committed snapshot or two events in
one envelope. It does not prove a provider-side or network cause.

This separate, non-arming branch reuses the Q294 forensic schema already
produced by the collector. For a sealed strict first-fault quarantine, it
cross-checks the duplicate record against the sole connection, sole exact
fault and last committed product state. The diagnostic exports only product
and subtype with an explicit no-root-cause claim. No event or level counts,
sequence numbers, raw digests, raw payloads, paths, or credentials are
exported. Missing or inconsistent evidence preserves the original generic
failure. The collector, rejection before append/publication, zero-reconnect
policy, resource limits, consumed scopes, live workflow and branch remain
unchanged. Discard this candidate branch to roll back.

No successful 30-minute qualification, third retry, 5-hour authorization,
holdout access, or validated alpha.
