# Offline recovery of the original archives, 2026-12-04

Run against development checkout `5c142fd29464edde4bb20da33e2346f2f4d5a9ec`.
The original bytes were recovered from an authorized local copy, not from
the failing private release transport. No archive, registry payload, raw
market records, positions or credentials were published. No new collection.

| Source | Verified local evidence | Scope |
|---|---|---|
| Frozen Q7 ZIP | 61,656,622 bytes, exact existing SHA-256 `0e49a7e2d7692452304ad5f555688182b4b74c1803c0b63f5094a4d526ca6b15` | Matching original; not a fix for the private GitHub release HTTP 401 |
| v34.1 original ZIP | 59,570,574 bytes, exact existing SHA-256 `8304562514657d3a6405255d595a8ce7e1f223eef2f0f15f157b8f18d6dacec8` | Matching original; no archived code was run |
| R14 registry bundle | Whole ZIP CRC, all 380 listed member SHA-256s, read-only SQLite integrity, and all 451 event-chain SHA-256 links agree with its internal anchored inventory; 30 nested package byte hashes match | Structural verification only; not independent attestation of the bundle's statements, execution of archived code, recreated history or qualification of any strategy |

The unchanged P1-B importer read the pinned 120s Q7 source manifest
`8f2e0ec88a601a92ab4c7bcd0e04b20536fbe46bbd8b3c7f67ae3c1d075c28e5`
and imported 5,177 records to an isolated local H13 store. H13's
`inventory --reaudit-raw` re-audited the raw chunk hashes; zero unpublished
attempts remained. Dataset receipt digest:
`0372809d62c5829bda89e0ae5769b9f13bff5d84d0d0f233f9ae657432589cbc`.

The unchanged F7 engineering attribution gate passed for both BTC-USD and
ETH-USD using its two archive parsers and exact accounting comparison.
Local receipt SHA-256 `af4d7d7f8ea8a0001b78758ac8eb4e76b98e0e60215c77791c60d41ae40822af`.
The stricter U2-F pre-packet execution adapter accepted BTC-USD, with 118
complete bars and F7 accounting parity, receipt SHA-256
`417942c79a9855b2ce20affc2c25c5e8e16428e8771fa44de54ff29d52f547a0`.
ETH-USD correctly stopped with `U2D_FINAL_GRID_NOT_FLAT`: do not discard the
residual position silently, fabricate a terminal fill, or tune the known
sample into a pass. Neither run establishes return persistence or OOS
profitability. R14 payloads and prior trials were not replayed or merged.

The unchanged Q298 extractor and original v16 one-hour audit also passed
for 152,069 source records / 41 chunks / 325,724,466 encoded bytes, with
the same manifest `08255d79f0a7f081921f370feca2e92686cde3dffbb406eadc23e918d43e73d7`
in both exact packages. On that pinned historical hour (not a fresh run),
the largest trailing 1,800s contained 167,339,328 bytes; the maximum
record count over those equally sized windows was 76,790. Max L2 receive
intervals by product were 535.753ms (BTC) and 494.597ms (ETH), with zero
over 3.5s in this archive. This does not diagnose the failed public 30m
run or bound future volume and staleness. The one-hour source exceeds
U2-F's current 64 MiB input envelope: do not silently raise it or treat
the hour as admitted execution evidence.

## Reproduction and next work

Use the original `p1b_frozen_q7_import.py`, `h13_native_store.py inventory
--reaudit-raw`, and `f7_real_attribution_gate.py` on the exact local
package (dependencies pinned in the P1-B workflow). Use
`u2f_pinned_archive_execution.run` on the imported sealed raw directory
with the pinned manifest and unchanged policy. For the separate one-hour
check use `q298_capacity_stress.extract_hour` and
`audit_v16_one_hour.audit_one_hour` on the original named source.
R14 is opened immutable/read-only: validate its outer CRC and
`REGISTRY_SHA256SUMS`, use SQLite integrity check, and recompute each
SHA-256 of canonical JSON `[seq,ts,kind,payload,prev]` from the fixed
genesis through the bundled head. Never execute Python from the ZIP.

Next independent research work: keep BTC complete-window evidence and
ETH residual-inventory rejection distinct; design a separately versioned
observed terminal mark method, with independent accounting and no
fake execution, before any strategy comparison. Preserve the original
R14 journal and import no trial identities without explicit reconciliation.
The remaining live 30m retry is still a separate owner decision.
**NO CONFIRMED EXECUTABLE ALPHA.**
