# Evidence needed before the next F4 real qualification

The original [failed run](https://github.com/minseogiiiii/quant-research-system/actions/runs/47490872100)
has one artifact, a redacted receipt, that establishes the receiving
collector's `DUP_SNAPSHOT` classification. Neither the job log nor the
artifact contains the rejected frame, the receiving state that classified
it, or subscription state. The receipt does not establish that a previously
committed product snapshot was replaced, that two snapshots appeared in one
envelope, or why an upstream service emitted an envelope. The collector's
handler only flags a parsed L2 snapshot for a product already seen in its
committed state or in the pending envelope; that explains the program's
termination, not how the duplicate originated. No original bytes can be
reconstructed from the retained status code.

The earlier candidate could export the subtype using only the producer's
manifest, even if the rejected bytes no longer existed (reproduced by
removing the fixture's retained frame). This branch independently reads
only a bounded private retained file and checks exact digest, byte count,
sequence, product, event index/count, and the earlier event in the same
envelope where applicable. Missing, altered, linked or structurally
inconsistent files emit no subtype. The broad fault and first-fault shutdown
are unchanged. Only the categorical subtype and product may be emitted;
neither raw bytes nor fingerprints, paths, or sequence values are added
to public results. An externally originated network cause is never attested.

No change to the live branch, one-use descriptor, reconnect policy, or
acceptance thresholds. This is a forensic correction, not a repair of the
real incident. Discard the candidate branch to roll back. Future diagnostic
market data collection before a root-cause conclusion is a distinct step
requiring explicit scope. Qualification cannot be guaranteed against a new
external feed failure.
