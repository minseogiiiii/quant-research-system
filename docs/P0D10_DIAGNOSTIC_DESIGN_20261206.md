# P0-D10 evidence collection and integration audit

The two failed F4 runs retained only sanitized receipts (15878467234 and
15920564747); original rejected envelopes, subscription history and exchange
labels are unavailable from retained public evidence. A2's receiver stopped
for DUP_SNAPSHOT, with no provider root cause. Pre-parser receipt state,
one-socket open and subscription counts, exact bounded rejected bytes and
independent parsed subtype distinguish a local re-subscribe from a second
message after an accepted snapshot, or a repeat in one envelope. A run with
no duplicate is not evidence of a fix. A verified subtype is not evidence
of why a provider emitted a message. Replay occurs after the original
collector rejection, not before it. Connection fencing and production
qualification remain distinct, and 180s/30m live qualification are not armed.

Only the separately confirmed diagnostic branch can launch one first-attempt
non-forced approval-only push with a new consumed scope. Fixed BTC-USD and
ETH-USD public market WebSocket, one socket, zero reconnects, 570s wall window
and 590s subprocess timeout, 120 MB archive and raw budgets, 9 MB frame cap,
200,000 record cap, 512 MiB RSS guard and 5 GiB host preflight. The originally
permanent-quarantine receiver is reused. The runner keeps archives/fault
payloads private and ephemeral; only reduced verified categories/counters
are uploaded, never raw messages. No order, API credentials for the exchange,
paid service or live approval for any other workflow. Rollback is dropping the
non-canonical diagnostic branch, not touching original evidence.

The canonical-to-forensic-candidate remote comparison was 46 commits ahead,
zero behind and 80 changed files on 2026-12-06. Do not merge wholesale; isolate
diagnostic-only workflow and runtime mode, then integrate the smallest
verified fix. Archive Q7/v34.1 and R14 authorized copies were recovered with
pins, while the private GitHub release transport remains unverified or 401.

Draft PR triage, not action on PRs:

| Draft | Next disposition |
|---|---|
| [#21](https://github.com/minseogiiiii/quant-research-system/pull/21) | Integration input; audit diff/contracts before extracting. |
| [#19](https://github.com/minseogiiiii/quant-research-system/pull/19) | Artifact transport prerequisite reference; do not run old long gates. |
| [#18](https://github.com/minseogiiiii/quant-research-system/pull/18) | Supersession review after exact final gate comparison. |
| [#17](https://github.com/minseogiiiii/quant-research-system/pull/17) | Supersession review; retain historical close evidence. |
| [#16](https://github.com/minseogiiiii/quant-research-system/pull/16) | Covered in newer guard; verify behavior before superseding. |
| [#15](https://github.com/minseogiiiii/quant-research-system/pull/15) | Regression reference; no standalone merge. |
| [#14](https://github.com/minseogiiiii/quant-research-system/pull/14) | Retain session isolation regression; compare modern epoch fencing. |
| [#13](https://github.com/minseogiiiii/quant-research-system/pull/13) | Forensics reference; keep gated/no automatic launch. |
| [#12](https://github.com/minseogiiiii/quant-research-system/pull/12) | Await separate long-run and recovery authorization. |
| [#11](https://github.com/minseogiiiii/quant-research-system/pull/11) | Await verified integrated 30m and separate five-hour authorization. |
| [#10](https://github.com/minseogiiiii/quant-research-system/pull/10) | Await approved persistent environment and 24-hour scope. |
| [#9](https://github.com/minseogiiiii/quant-research-system/pull/9) | Independent research/workspace track. |
| [#8](https://github.com/minseogiiiii/quant-research-system/pull/8) | Historical evidence; exact newer candidate must requalify. |
| [#7](https://github.com/minseogiiiii/quant-research-system/pull/7) | Blocked on remote private transport; original local archive recovery distinct. |
| [#6](https://github.com/minseogiiiii/quant-research-system/pull/6) | Keep original access and runner parity gate; not merge ready. |
| [#3](https://github.com/minseogiiiii/quant-research-system/pull/3) | Independent exploratory research; no alpha or live authority. |


## Native-path preflight follow-up

The approved attempt 47603325257 consumed its one-shot scope but exited
before a socket opened (214 ms, code 1, no manifest). Independently
reproduced the writer constructor's rejection: its legacy native
non-supervised 180-second ceiling still refused the diagnostic receiver's
560-second configuration (`P0E_REAL_PREFLIGHT_BOUND`). The initial
synthetic fixture could not detect this native-only mismatch. The new
writer mode requires the exact fixed diagnostic tuple and specific
quarantine stop reasons. A new native Node pre-connect fixture opens and
seals a diagnostic writer using the exact limits in an isolated namespace,
without creating a WebSocket. The old native preflight and 1800-second
qualification scopes remain unchanged. No second market launch is armed.
