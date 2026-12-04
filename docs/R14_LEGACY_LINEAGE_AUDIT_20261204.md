# R14 legacy experiment lineage boundary

The recovered R14 is a legacy events journal, not an H5 preregistered trial
journal. The repository now has an offline reader to check its declared
links from independently supplied exact archive, SQLite and event-head pins:
`python btc_eth_terminal/scripts/r14_lineage_audit.py ARCHIVE --archive-sha HASH --sqlite-sha HASH --head HASH`
with the existing backend/scripts `PYTHONPATH`. It never executes code,
opens an exchange connection, migrates a registry, or reads external datasets.

## Original local replay

- Verified 451 hash-linked events using the legacy Unicode UTF-8 representation:
  applying H5's escaped JSON representation would disagree on four events.
- Reconciled all 22 locally planned experiment lifecycles against their frozen
  protocol and code record. 17 completed and five failed; 13 historical
  imports remain a separate category. There are 145 matching start/end log
  pairs, including six nonzero exits. Both failed trials and nonzero run
  exits are retained; a successful retry does not erase a failed run.
- Verified 230 prior dependency links, 33 protocol references, 22 analysis
  source records, 145 run-log hashes, 30 nested package ZIP hashes and 810
  declared nested member hashes. These are source-bundle consistency checks,
  not replay of data or validation of the archived claims.
- Private aggregate output SHA-256:
  `2574f4bbdc4346d6877764e1f2a7695de65c8f8d96e3ad05ec6e269ea923a85d`.
  No private record, code, log, position, or manifest paths are published.
- 29 targeted local tests passed, including H5/U2-B/U2-C regression and
  negative fixtures for rehashed terminal drift, unresolved dependency,
  tampered nested bytes, missing terminal, and incorrect pins. Ruff passed.

## Admission and rollback

Admitted H5 trials: zero. R14 has no H5 PLAN journal linking verified
dataset/code/cost/split hashes to the unchanged U2 model and result contracts.
Structural comparison does not establish independent provenance, unseen
holdout status, repeatable strategy performance or actual fills. Do not
generate retroactive H5 identities. Next research work is prospective:
establish a new dataset catalog and preregister a separate plan before
evaluating returns. Revert this development commit to roll back; no data
migration or repository runtime integration was performed.
