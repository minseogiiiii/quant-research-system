# Prospective dataset metadata preflight

The H13 store remains the writer and H4 remains the catalog producer. This
opt-in reader consumes their existing pinned H4 metadata rather than reading
return series or creating another store. It checks the catalog's content
pin, source identities, receiver-clock intervals, split ordering and
embargo. A separate pinned policy supplies a protocol digest, a declared
freeze time, the review-history cutoff, and the known inspected source pins.

A declared holdout cannot reuse an inspected source pin. Every candidate
must start strictly after the later of the declared freeze and review cutoff,
plus the embargo. An altered manifest hash alone cannot rehabilitate a row
whose receiver clock is still too early. Equality at the boundary is refused.
A mixed catalog containing a rejected holdout fails the metadata preflight
rather than silently dropping it. Development sessions retain their roles.

With the H13 dependencies and existing backend/scripts PYTHONPATH:
`python btc_eth_terminal/scripts/h4_prospective_preflight.py CATALOG SCOPE --catalog-sha EXPECTED --policy-sha EXPECTED`.
No catalog regeneration, experiment registration, order path or credential
access is performed. Inputs must be operator-selected and independently
pinned. Exit 0 is metadata eligibility only; exit 2 means no holdout or at
least one rejected holdout.

## Verification and remaining gate

- Original local Q7 H13/H4 inventory: one development session, no declared
  holdout. A separate in-memory negative control rebuilt a pinned H4
  candidate with Q7 labeled as holdout. The preflight rejected the known
  source manifest. The control policy is not a strategy preregistration.
- 10 targeted tests (including existing H13 and H4 tests), repository Ruff.
  Local aggregate receipt SHA-256:
  `2299c4cc6f863a7e773ebcbc06fc45ac5a26bef93ceab6bafc12c5da78ab08ae`.
- This does not attest the freeze time, source-clock authenticity, data
  access history, feature availability, independence, or point-in-time
  training. Before OOS, evidence must establish those independently; do not
  create a new identifier for already reviewed samples. No OOS or capital
  approval and no capture started. Revert the development commit to roll
  back; no persistent store or catalog was changed.
