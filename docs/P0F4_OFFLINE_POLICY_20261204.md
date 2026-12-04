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

## Clock and sealed-byte fixture evidence

The Linux integration run 47305117628 on
`295dda8f99dc779cc228320d365595e7de028f71` passed all jobs including
the GitHub F3 receipt pin and network-isolated tests; no new artifact.
The guarded fixture now injects a test-only Node preload that marks the
process clock at startup and exit. Python brackets the clock offset rather
than assuming an identical origin, requires at most one second of startup
uncertainty, and rejects inconsistent anchors or a receiver span outside the
observed process bounds. Both endpoints are ranges, not inferred exact times.
The already-pinned archive scan adds UTF-8 wire bytes and actual JSONL bytes
and verifies each chunk's manifest byte count. Synthetic fixtures are still
permanently quarantined. These checks do not attest an exchange timestamp,
instant of fsync, or actual 30-minute run.

Before extending the live path, reconcile existing stricter limits: F2 TAP
and archive checks stop at 500,000,000 B and F4's inherited quarantine audit
has a 1 GiB aggregate limit. The operating plan's outer disk ceiling does not
override either reader. F3's 46,834,068 B in 185.066685109 s extrapolates to
about 456 MB at constant rate for 1,800 s, not a peak estimate. Specify and
stress a common end-to-end envelope before any live launch; never raise one
cap in isolation. For the seven SSE windows, reuse Q18 slot-drain and source
session boundary checks, plus the F3 versioned comparison; do not interpret
intentional out-of-window gaps as feed gaps or report continuous SSE.
Rollback is limited to this development commit and its fixture integration.

The historical Q18 run 45001633746 did succeed on its separate observer
workflow; the GitHub connector now lists no retained artifact for that run.
This is evidence for reusing the topology, not a transferable byte/digest
receipt for the current F4 branch. The clock/byte checkpoint passed 32 local
targeted tests and repository Ruff, including mismatched seal-byte rejection.

## Segmented ledger checkpoint

Clock/byte verification passed Linux run 47306149318 on
`554f728ac04de6cf626810fe7a0d6e511fd3f461`. The new offline ledger validates
the seven fixed windows against separate publisher, HTTP and SSE receipt
sequences. Both publisher endpoints are independent anchors; matching
but truncated client sequences cannot redefine them. It also checks stable
source session IDs, two products, increasing versions, F3 byte/row caps,
slot release before the next window, and read-only state. It explicitly
does not claim a continuous SSE connection, operational wall-clock
coverage, live authorization, or actual socket validation.

Five synthetic validator tests and seven existing policy tests pass locally.
Next: obtain the independent endpoint anchors under the actual engine lock;
collect the HTTP/SSE digests through the real loopback gateway; exercise a
compressed, explicitly non-live fixture plus load/cap negative controls
without advancing 30-minute or 5-hour gates. Rollback by reverting this
development-only commit. No production or research path was changed.

## Seven-window loopback evidence

Linux run 47319307850 on `543cd52b59216d2479a3afccfbebd44f13da77ac`
passed the validator checks without connecting live. This next fixture uses
the real v36 gateway over loopback and real engine publication for synthetic
BTC/ETH books. It reuses F3 frame and exact-version checks. The publisher's
start/end anchors come from the engine under its lock; clients do not choose
them. Seven logical windows opened 14 real SSE sockets, matched 21 states per
product against the publisher and versioned HTTP, and drained all slots.
A one-field corruption failed the parity gate. After source stop both
products' snapshots returned 503 and old versions/cursors returned 409.

The gateway lifespan runs on an injected test clock without modifying any
transport constant. Planned open/close/drain times passed to the checker
are logical fixture times, not observed 240/120-second wall times. No
Coinbase connection or long-run resource claim. The Linux job's isolated
namespace explicitly enables only loopback for this test. Local loopback
plus the five pure ledger tests passed (six total), as did repository Ruff.
Next: qualify the stricter common byte/row/lag envelope at sustained and
burst load, then join the real readiness clock and observation windows in
the bounded offline runner. Roll back this test, workflow and documentation
with a single development-branch revert.

## Capacity reconciliation

Linux loopback run 47324404113 on
`76bc6eb32f2588ef57c61267ef5d3759cad74416` passed, with the exact F3 pin and
network namespace containing only loopback. This does not qualify the live
duration. The 30-minute execution envelope is limited by the strictest
participating stage: 500,000,000 encoded JSONL bytes, 200,000 messages and
9,000,000 encoded bytes per line. A separate raw-frame budget still applies.
The 1.62 GB outer allocation ceiling is not a transport promise. Per-SSE
limits remain 64 updates per burst, 256 retained states per product,
300 seconds per transport, plus the unchanged F3 frame/stream/receipt caps.

A conservative constant-rate arithmetic reference uses all F3 sealed bytes
over the F3 ready span: 455,518,628 B for 1,800 s, leaving 44,481,372 B
of the stricter cap. About 9.8% above that reference exhausts the envelope;
this is not a forecast or evidence for raising the limit. Bursts, reconnects
and larger messages remain separate failure modes. The constant-space
ledger checks bounds before committing counters, permanently rejects an
over-bound attempt, and is wired into the synthetic sealed-archive scan.
The logical count test processes 200,000 measured-length placeholders, not
500 MB of real traffic, I/O proof, or a long-run timing claim. Unchanged
socket regressions verify stale retention/cursor denial and 8-slot
saturation/release. No exchange connection, no cap increases.

Next: combine budget monitoring, collection readiness and publication clocks
in one network-isolated runner that drives the seven windows while the
existing collector is running; enforce and measure bounded abort/cleanup
instead of accepting a completed prefix. Preserve clock/byte and socket
negative controls. Rollback by reverting this development-only checkpoint.

Local checks for this checkpoint: repository Ruff and ten tests comprising
five capacity boundaries, two unchanged gateway backpressure controls, and
three guarded collector/clock fixture cases.

## Guarded source-to-gateway fixture

Linux capacity run 47328961327 passed on
`27489d60028ade59f24af163b478eee999a62148`. The next checkpoint composes the
existing Node fixture (not an exchange), process witness, PID/UID-bound TAP,
actual gateway and independent replay in a single bounded run. It reconciles
the sealed archive's byte/message counts against the independent TAP and
uses the previous exact HTTP version, SSE publication and EOF controls.
The new collector monitor checks TAP rejection while the process is still
running; fixture tests inject a one-byte TAP ceiling and require denial at
the monitor tick, full process reaping and reader/gateway cleanup. The
ordinary 180s capture path and prior live limits do not change.

This is one short continuous fixture stream per product, not the separately
verified seven-window loopback or a production-duration claim. The Dot shell
disallows AF_UNIX creation, so compound success and injected overflow depend
on isolated Linux CI, not mocks or an exception to the socket policy.
Next: after CI, run actual segmented clients against the same TAP stream in
a bounded synthetic schedule (explicitly not 1800s); verify there is no
silent middle omission, reconnect session drift or old cursor resurrection.
Rollback by reverting this isolated development-branch commit.

The existing trusted P0-E production launcher refuses durations above 180s.
That gate remains unchanged. Any future 30-minute diagnostic needs its own
approved entry contract and evidence; passing this fixture cannot silently
widen the existing launcher.

## Bounded readiness schedule for the combined offline run

Run 47333418051 on `f06b7ebd32bbfdb9ef8d73b466e74f455dcf9886` passed
both actual IPC and the induced TAP-overrun test under loopback-only Linux.
This checkpoint prepares a strictly fixture-only 35s capture for seven
additional 2s logical socket windows with nominal offsets 2, 6, 10, 14,
18, 22, and 26s, all relative to observed readiness. A 500ms opening
budget, minimum 2s dwell, slot drain cutoff, stable synthetic source
identity and exact both-product readiness are prerequisites. A separate
post-seal assertion reconciles the in-process readiness observation to
the independently bracketed archive readiness and rejects a run ending
before the final window reserve. Tests include a short dwell, drain leak,
gapped/switched source, and wrong-mode launcher refusal.

The now-available 35s fixture uses the guarded collector and real
archive/process evidence, but does not yet exercise any window over its
actual TAP. The real launcher and 1800s policy are unchanged. Next, wire
a single bounded segmented client against that TAP, collect broadcaster
open/close anchors independently, and on failure revoke with process and
socket cleanup. No simulated time may be reported as a real 30m run.
Rollback by reverting this development-only checkpoint.

Local evidence: four schedule/collector tests and repository Ruff passed.

## Joint segmented fixture

The 35-second source/clock and readiness schedule passed Linux run
47338046119 on `0181f5eae7d00e47b3ba42016145669b0d7f15fd`.
The new offline-only runner connects the existing guarded collector, TAP,
engine publication ledger, 14 loopback sockets and versioned HTTP in one
run. Each opening anchor comes from the engine's atomic snapshot, never
from the client's first response. The closing boundary comes from the
publisher lock at the measured end of the window; both peers must receive
it before rotation. Only the in-window version range contributes to exact
parity; later frames remain bounded and checked on the wire. The full
archive and its counts still reconcile against the independent TAP, and
post-EOF quote, old version and cursor access is revoked.

Only the fixture socket rotation uses the injected clock. Readiness,
opening, closing, drain, and process durations use actual monotonic time.
This does not exercise 240/120-second real-time windows or authorize real
collection. Synthetic book producer/loopback can be tested locally;
the Node collector plus AF_UNIX TAP and seven windows require Linux CI.
Keep the new path fixture-only; rollback by reverting this commit.

Local loopback with an independent in-memory synthetic publisher matched
35 states per product through all seven measured windows and confirmed EOF
denials. Five ledger regressions and Ruff passed as well. This precheck did
not use the Node/TAP fixture; the required integration runs in Linux CI.

## Verified integrated fixture and aggregate receipt

Linux run 47342966443/job 145075266088 passed 53 tests on
`d25fb5cc20c5f3cd847bdf56624e9d5dad48cb1a`. Its synthetic-only log recorded
40.031670238s of ready data, 324 sealed messages (157,697 encoded bytes),
seven windows, and 21 exact states per product. It did not connect to
Coinbase or prove a real 30-minute run.

The successor workflow emits one small aggregate JSON only after the joint
test's assertions; its artifact step runs only if the entire offline suite
passes. Receipt fields bind the exact GitHub source/run/attempt, explicit
non-approval flags and measured counts, resource sample digest, archive
manifest digest and TAP byte digest. No raw records, session identity,
credential, work path or quote payload is retained in the artifact. The
loader is fail-closed on SHA, size, ZIP entry inventory, CRC, source identity,
window coverage and authority flags. The downloaded ZIP digest and job
success must be verified externally before using the receipt as evidence.
It cannot authorize market access, 30 minutes, 5 hours, research, or orders.

Next: verify the real uploaded aggregate and build a separate 30m preflight
contract before any launch. The existing 180s launcher remains independently
strict. Rollback by reverting this development-branch commit.

Aggregate attempt 47347626792 failed after the joint fixture checks:
the encoder read the manifest SHA at the top level of the assessor output,
but the trusted pin is on the nested, independently verified archive
witness. The failed run produced no aggregate and remains failed. The
successor resolves only that field path, rejects a missing witness pin,
and exercises the actual nested encoder shape through ZIP validation.
No threshold, state parity, duration or authority setting changed.

## Exact aggregate verification and separate 30-minute preflight

Linux run 47352842364, attempt 1, job 145109530282 passed on
`79196e8aa7bedfe3fc5d59301520e9f35469f632`. Artifact 15851715077
(687-byte ZIP) was downloaded and independently matched to the GitHub SHA-256
`254f7009f581fbae2f2fd5454d39531e88512a1303722eaa9d7eeb18ce2e0993`.
Its sole receipt passed CRC, source/run/attempt and safety checks: seven
windows, 20 exact states per product, 40.029388178s ready, 324 messages and
157,697 sealed bytes. TAP-to-archive byte parity, replay parity and EOF
revocation passed. This is synthetic; it is not a second real-market run.

The new preflight accepts only the exact prior F3 and F4 ZIPs, computes
candidate resource and window limits from existing contracts with the
strictest shared source/consumer caps, and returns no launch authority.
Ubuntu CI verifies the GitHub artifact identity and the actual ZIP bytes
before its network-isolated tests. Artifact expiry is a fail-closed condition;
refresh evidence explicitly rather than using an arbitrary substitute.
No launcher, public network path for the collector, or 180s change is added.

Q18 supplies the seven window lengths and the existing Node receiver, not
30-minute admission: its legacy observer budgets are looser, its resource
sampling is minute-scale, and its Node path can attempt reconnects. Next
implement and exercise a separate guarded entry adapter offline: preserve
the fixed public source, abort and reap on first source loss or overrun,
enforce the candidate envelope online, verify actual target-host resources
and confirm execution scope. Revert this development commit to roll back the
preflight without modifying any prior receipts or raw evidence.

## Strict producer behavior, fixture only

Preflight run 47358089990, job 145127920702, on
`a428bfc1a3cef18c149147feadadb9d3f5cae353` passed the exact ZIP pair and
62 network-isolated tests. The subsequent fixture-only profile exercises
the existing P0-E receiver and writer without a new launcher. It bounds
encoded frames to 9,000,000 B before queueing, bounds admitted records to
200,000, refuses configured raw/encoded budgets above 500,000,000 B, and
seals on first source failure with no second connection. The experimental
finish reason is accepted by the writer only for synthetic evidence.
The real P0-E 180-second duration guard and old reconnect paths remain
unchanged. Tests keep a first-gap failure quarantined, reject a snapshot
that cannot fit before writing it, and reject scope drift before creating
an archive. The first synchronous mock close exposed an orphaned fixture
interval; it now schedules ticks only if the mock socket remains open.

Next verify the joint Linux run with the new mode, then add production
clock/early EOF evidence and resolve the single-use public entry's
scope and host admission separately. Roll back this fixture profile by
reverting its commit, not by changing prior evidence or disabling gates.

## Strict fixture verification and TAP termination witness

Strict producer fixture run 47359056800/job 145131311468 passed 66
network-isolated tests on `a4c5bd63d3759197429f4ec07bd86a59bbf29a12`.
Artifact 15851274776 was independently checked against the official ZIP
SHA-256 `d4ae76f223058ade87eb5dfd04bd42347703f8a786b369776e8c1fef16a69da6`.
Synthetic witness: 40.033166239s ready, seven windows, 21 exact matches
per product, 324 messages and 157,697 sealed bytes. No Coinbase collection.

A healthy-looking prefix followed by TAP EOF is not completion. The
existing collector now emits a private atomic clock/count marker in
strict fixture mode only, after the writer confirms the durable seal and
before intentional TAP EOF. The observer requires exact TAP counters,
a bounded ready-to-seal duration, and a regular bounded marker. The parent
independently brackets both producer times inside the observed process
lifetime. A missing marker is a terminal early-EOF failure even if the
last observed book was healthy. The normal monitor and session guard
reap the child and its descendants on that failure. The fixed 180s public
path and default TAP witness do not depend on this fixture marker.

The Linux suite uses actual process/AF_UNIX transport and deliberately
closes the receiving half while the synthetic source is alive. Roll back
the marker and observer hook by reverting this commit. Next: validate
this fixture evidence, then qualify runtime window rotation at native
clock values and bind the one-shot public entry to exact source, scope,
and host admission. No live launcher is added here.

## Verified EOF witness and native-clock fixture rotation

EOF witness run 47363540785/job 145147145406 passed 68 network-isolated
tests on `47d48c57767ee65213fbaf440d05972cdca25dfb`, including a real
early TAP socket close with process reaping. The pinned ZIP artifact
15855103127 matched SHA-256
`699d32560a4d8c07faf5295df4a396f43a30ec0d6c9b4ad6ce2b78649b219418`.
The normal synthetic run measured 40.013380310s, seven windows, 21 exact
states per product, 324 messages and 157,697 encoded bytes.

The joint seven-window fixture now uses the gateway's own monotonic clock
for all 14 natural rotations, without a global clock patch. Only the
loopback archive-simulation instance can select a 1–5 second lease; both
default modes remain at 300 seconds. Polling is limited by the remaining
lease. Every stream must deliver the independent publisher's closing
version before rotation; both rotations and slot drain must occur before
the next slot. The final gateway counters must show 14 normal rotations,
no aborts and no open SSE slots. A second regression measures EOF on a
quiet socket and confirms that the lifetime override cannot reach LIVE_SOURCE.
The older logical-date loopback test is retained as a separate ledger test.

This validates real elapsed fixture leases, not the proposed 240s/120s
windows on actual Coinbase data. It does not arm any market run. The next
step is a fixed production window lease/schedule contract that fits the
20-second inter-slot cooldown, with offline dry-run of the launch arguments,
scope, source identity and host admission. Revert this development commit
to restore previous runtime rotation behavior.

## Verified native-clock capture and production lease dry-run

Native-clock run 47369238287/job 145167328870 passed 70 network-isolated
tests on `4ff4631e1cabf4ad4262dce2f4d81e0c011f6f03`. The ZIP artifact
15858854069 matched SHA-256
`b62a2b7a7acc283b8db8ceb0d7cd305266ec0c6f55d0e8a81a67a036f6a2f363`.
The joint synthetic path recorded 40.028326955s ready, seven windows,
20 exact states per product, 324 messages and 157,697 encoded bytes.
It verified all 14 native rotations and zero aborted sockets. Preflight
now pins this exact aggregate and continues to reject weaker or unrelated
claims. This does not authorize public runs.

The offline 30-minute lease ledger freezes the existing 240/120s
observation lengths. Each slot admits two single-use reservations keyed
to the fixed source session, with a 2s open allowance, the existing 2s
closing-anchor allowance, rotation at nominal close +8s, and a +15s
drain deadline. It preserves 5s before each subsequent slot and 75s after
the last drain before the 1,800s cutoff. A later slot cannot open before
the prior slot's two measured expiries and zero active slots. Sample
validation exercises clock edges, skipped or duplicate peers, early
rotation and late drain without waiting 30 minutes or contacting Coinbase.

No gateway hook for live leases or public launcher is enabled by this
change. Next wire the lease contract to the actual gateway and source
session in an isolated dry-run before arming any entry. Revert this
development commit to roll back its lease plan and evidence pin.

## Verified fixed-lease dry-run and real TCP reservation wiring

Run 47374604832, job 145186262354, on
`7786d7c92ba44b52571a711049220e0734d8bbd1` passed 74 network-isolated
tests. Artifact 15861687561 matches SHA-256
`cab82aff7bc472eb44e2bd07b912516f7d74ef2beb9dd3d3853fad2f0f8c2128`.
Its joint synthetic witness showed 7 windows, 20 exact states/product and
40.034330834s ready. It did not exercise production duration.

The loopback-only archive fixture now requires the lease ledger to claim
the atomic snapshot session, product and opening version **before HTTP
200**. A rejected lease releases the socket slot and starts no SSE
stream. An accepted lease sets the gateway's absolute monotonic rotation
deadline while retaining the default live route's existing 300s cap. Both
normal rotations, the independent closing versions and zero active
streams must be certified before advancing the next slot. Client input
cannot select a lease or enable the callback. A callback cannot be
installed on LIVE_SOURCE or combined with the independent fixture timeout.

Local in-memory loopback completed all 14 lease claims and rotations,
with 26 exact matches per product and EOF revocation. It is not Node/TAP
validation. Linux CI runs the joined Node/TAP proof and the rejection
test, in addition to the exact evidence checks. Revert the development
commit to roll back the optional binding. Next implement the exact-source
one-shot launch dry-run and host admission contract before wiring any
market-run implementation. No actual market collection was started.

## Verified TCP binding and non-arming host dry-run

TCP lease binding run 47376226471/job 145191921559 passed 75
network-isolated tests on `a3fc0dd4cf99014f8b08f60523929516fe355ea4`.
Artifact 15861702067 matched the official SHA-256
`6902376408fe00c3853d0f741942c1da071b39a15d8001acb4680e74088fd950`.
It recorded 40.033870920s of synthetic ready time, 324 messages,
157,697 encoded bytes, seven windows and 21 exact states per product.

The separate launch dry-run requires that exact aggregate and the F3
receipt, plus SHA-256 pins for 11 critical runtime files witnessed on the
binding commit. It checks a fresh absolute scratch target, Linux, disk
admission, and an actual local AF_UNIX PID/UID handshake. Its tiny probe
uses a private temporary directory and removes it; the intended capture
target is never created. This is not full checkout or host attestation.
It reports zero attempts and cannot authorize a capture, launch a
collector, or place an order. The Dot shell denied AF_UNIX as expected;
Linux CI is the positive host witness. Roll back by reverting the
dry-run commit. Next verify end-to-end CI and wire the explicitly gated
one-shot launcher, keeping zero reconnects, both socket deadlines and
original evidence. Do not arm the collector before that path is verified.

## Verified host dry-run and persistent one-use reservation

Host dry-run 47377179743/job 145195274490 passed 79 network-isolated
tests on `38160d9b867cc6cff96a08ee5b01704477c891f1`. It explicitly
verified the local Linux PID/UID handshake and all 11 critical source
file pins without arming a collector. The separate synthetic ZIP
artifact 15861927531 matched SHA-256
`5ffa5ea5e417c5c9e013eba43b66e92b4db3fe26fa0fcdd4a17e84da3c3e4e93`;
joint witness 40.025173685 seconds ready, seven windows, 20 exact states
per product. No public collection ran.

The one-use reservation module validates both the independently approved
scope and trusted orchestration envelope: exact repository, development ref,
head SHA, run identity/attempt, evidence digest, bounded admission time,
fixed read-only BTC/ETH scope, exactly 1,800s, no reconnects and no orders.
It atomically burns the scope and run markers on an operator-owned private,
persistent ledger and syncs them before returning. An ambiguous write or
reused run never renews an approval. Tests use synthetic approvals only,
including 16 racing requests, a second run trying the same scope, a second
scope trying the same run, a failed sync, expired scope, altered evidence and
permissive/symlinked ledger. Reverting this code does not erase a marker.
A local marker is not authorization and this commit adds no external approval
source, launcher, or public trigger. Next integrate the production-only
receiver contract and pin all runtime code at the verified entry commit.

## Verified reservation and fixed parent-to-receiver handoff

Reservation run 47380650104/job 145207523539 passed 85 network-isolated
tests on `94a037eac12cce681f40f79b75a2190155bafca9`. The independently
downloaded ZIP 15864190823 matched SHA-256
`5216af71954bbf94eb956dddc1333a7678d1479695a82366750510be6a8903c7`.
The joint synthetic path had seven windows, 20 exact states per product
and 40.030110577s ready; no public capture ran.

The Python supervisor adapter encodes a canonical, bounded frame only
after burning the one-shot reservation. A separate Node parser validates
the actual parent PID, a brief expiry, evidence/run/source fields,
fixed 1800s limits, no reconnects, no orders, and exactly one canonical
frame through an inherited FIFO. It rejects a regular file, a writer
that stays open, extra or malformed frames, widened limits, and a wrong
parent. It does not execute any command or connect to a venue. The
private pipe is a local handoff, not an authorization source; the eventual
entry must still obtain and verify independent authorization before
creating it. No existing public or fixture collector entry changed.
Next wire this helper into the existing bounded producer and supervised
shutdown path, first under isolated validation. Revert this commit to
remove the handoff helpers, not to reset an already consumed reservation.

## Verified handoff and restricted receiver branch

Handoff run 47381481060/job 145210470019 passed 89 network-isolated
tests on `1d3900e72cfae3474d039e321e745e022185f3f9`. Artifact
15862384263 was independently checked against ZIP SHA-256
`197a97d709549ae3c4f8d6d49efe08343a3edd9ce00cddce5596be8dca854196`.
Normal synthetic evidence: 40.021329123s ready, seven windows, 21 exact
states per product, 324 messages and 157,697 encoded bytes.

The existing producer and writer now recognize a separately gated
supervised 1800s mode. It requires the inherited parent-bound scope,
fixed budgets and same-owner private TAP, and will not initiate a
Coinbase connection until local TAP connect and parent freshness are
confirmed. A lost TAP or first source fault ends strict capture without
starting another connection. Invalid scope is rejected before creating
an archive; a stale local TAP exercises zero-message quarantine.
The legacy non-synthetic mode remains capped at 180s, and prior
fixture paths keep their synthetic scope.

CI verifies the old exact runtime against its existing reference checkout
rather than claiming this changed source already ran. Current-source
negative producer probes and the full synthetic suite execute offline.
No workflow arms a public 30-minute run. Next integrate the Python
supervisor and production TCP leases, then qualify the new exact
runtime and independently verify its execution scope. Revert this
development commit to restore the previous receiver branch.

## Restricted receiver verification and owned-process supervisor

Receiver run 47386089245/job 145226684363 passed 92 isolated tests
on `fe5a96dce198b7767e7f7c7ad9624a3082cf2ef6`. The independently
downloaded ZIP artifact 15868097001 matched
`abdf86ffd2738872792a3701be73599c633a98fe1b691898751de5c8ab97b6fb`.
Synthetic evidence: 40.022545438s ready, seven windows, 20 exact states
per product, 324 messages and 157,697 B. Actual native producer
negative probes in an isolated network namespace refused drift and
confirmed a stale TAP seals an empty archive with no reconnect.

The new supervisor builds a fixed-minimal environment and monitors
a separately started, owned 1800s receiver process session. It latches
TAP failure, enforces process/log limits, requires independently
bracketed native clock and seal evidence, and reaps the process group
even on guard initialization failure. An expected process exit number
without clock/seal evidence is rejected. The strict receiver now
writes its own native start/exit clock anchors without a fixture
preload; the observer accepts exactly 1800s only in the non-fixture
guarded mode. This module does not launch the public collector and
does not admit any archive on its own. Revert the development
commit to remove this supervision path. Next implement the distinct
1800s archive/replay assessor and real-clock slot composition before
a one-shot operational launch.

## Verified supervisor and supervised 1800s archive qualification

Owned-process supervisor run 47386987860/job 145229836737 passed 96
network-isolated tests on `fa3a0bea486c91f8e3e9b42e70ded61adc9dcc29`.
The independently downloaded ZIP 15868416982 matched SHA-256
`c52a0b27b2c0749af88e19053c3a256eb0656133ae3dca16503cb1d7c23a7217`.
Synthetic fixture: 40.032924214s ready, seven windows, 19 exact states
per product, 324 messages and 157,697 encoded bytes.

A separate 1800s archive assessor pins the supervised producer marker,
exact public source/products/channels, no gaps or reconnects, permanent
quarantine, the strict 500 MB limits, and clean timed shutdown. It reuses
the three independent replay witnesses and verifies exact TAP bytes,
event counts and final book digests. It also reconciles the native
parent/receiver clocks, minimum sustained TAP coverage and both-product
trade and book coverage. A 180s or fixture receipt cannot qualify it.
The original short/fixture audit explicitly rejects supervised manifests
and retains its original duration gate. New tests include 1800s of
synthetic receiver timestamp arithmetic without waiting or claiming market
data. No archive is admitted and no live run or order is enabled.

Revert this development commit to remove the separate assessor. Next bind
the production seven-slot lease schedule to the real read-only gateway;
only then compose it with the receiver, supervisor and assessor using
a separate bounded one-shot launch contract.

## Verified supervised archive audit and production slot attachment

Archive-assessor run 47391501547/job 145245785721 passed 108 isolated
tests on `89b10bcc06b5c060a8ad70cc6e42ebd6a5454edc`.
The independently downloaded ZIP 15870736774 matched SHA-256
`05a0d73300fc4b3ef4ca77a0c2205bf1a1627adcab4fdce651210ae261c8d2ed`.
Synthetic joint result: 40.034333726s, seven slots, 21 exact matches
per product, 324 messages and 157,697 recorded bytes.

The supervised gateway now applies the fixed 30-minute schedule to
the same independent HTTP/SSE/publisher parity engine already exercised
by the joined fixture. Slots are anchored to first dual-product readiness
and bound to a single verified live-source session. They require 240/120s
of parity, native absolute stream deadlines, exact opening and closing
anchors, both products' orderly rotations, slot drain and post-EOF
revocation. The callback is private to the loopback live-mode server,
separate from the synthetic-only override, and cannot extend the
existing 300s per-socket cap. Local tests measure a short absolute
deadline on synthetic data represented by the live wire schema;
they check production timing arithmetic without waiting 30 minutes.
The full joint fixture should still validate all 14 rotations offline.

No dispatcher, data promotion or actual public capture is added. Next
compose the exact collector, process monitor, window transport and
post-capture witness in one new entry, run the end-to-end isolated
dry-run, and verify exact runtime and operational authorization before
arming a single public attempt. Revert this commit to remove the
additional gateway scope without touching the legacy paths.

## Verified production gateway and standalone one-shot composition

Gateway run 47392288601/job 145248545732 passed 111 isolated tests on
`3e5101fbe8e7bd3c3f50a5ca90c3b9f2a8adc5d2`. The pinned ZIP
15871411325 independently matched SHA-256
`e24a08f67b75a0f2239dcc8ac951cc4b3599ca78cf7e620edb860ae962cdd763`.
Its synthetic joint witness kept 40.021294022s ready, seven slots and
20 matching states per product, 324 messages and 157,697 encoded bytes.

The separate one-shot Python entry now combines exact checkout and
artifact verification, actual host probing, persistent reservation,
private FIFO, scoped collector, PID-bound TAP, native clocks, seven
loopback SSE leases, three-replay quarantine audit and final proof.
Missing scope or altered evidence fails before reservation or capture.
The source commitment covered by approval is computed over actual
tracked backend/script code files and rejects modified or extra code.
The composition starts at most one process session; a failed attempt
does not reset either reservation and exposes no raw payload. Success
can only report both-product HTTP/SSE, archive/replay and EOF agreement;
it grants no research admission, orders or 5-hour approval. CI builds
the exact current entry digest in non-arming mode, and tests real closed
local IPC with no external network.

The entry is a library under a trusted dispatcher, not an active trigger
or general CLI. No public collection was started. Next verify exact CI
and add the explicitly bounded one-use orchestration entry, confirm the
operative scope/host, and only then run one 30-minute public attempt if
permitted. Revert the composition commit to roll back; never remove
existing reservation markers or raw quarantine evidence.

## Verified composed entry and bounded dispatch decision

Entrypoint run 47396595722/job 145263649921 passed 116 isolated tests
on `53a6b3f3ef4efa45a75b21888edd8ea201bb7d2f`. The composed dry-run
reported zero attempts started, no authorization and the exact evidence
SHA-256 `f82bf7c06485c3874ae9d6155264bb9c78019896961e991ecc3cb80d57ecdb49`.
The downloaded fixture ZIP 15873312231 also independently matched
`cd3f59fa1e8363cd8f0f542dad80eb0db3ce90ea9a90b9a99e1b838335396b6a`:
40.042378896s ready, seven synthetic slots, 20 matches per product.

The dispatch contract rejects an altered runtime SHA, forged proof
reference, expanded scope or rerun. On the fixed development branch,
only a new single-parent commit adding the approval descriptor can
qualify; it cannot carry any runtime or workflow edits. The exact
runtime must match an independently reviewed CI record. Before starting
a child, a future dispatcher must use a successful create-once remote
ref to prevent cross-run duplication on ephemeral hosts, in addition to
the process-local persistent scope record. An absent, conflicting or
ambiguous response fails closed and is never retried. Tests use in-memory
remote responses and no GitHub write API. No public trigger, authorization
descriptor, GitHub lock ref, or market run was created by this commit.
Next attach the actual GitHub runner adapter to this scope and verify it
in dry-run mode, then evaluate whether the user-approved one-time public
validation can be armed on the exact candidate. Revert the development
commit to remove this dispatch contract.

## Verified dispatch contract and trusted GitHub runner transport

Dispatch run 47397386995/job 145266434495 passed 120 isolated tests on
`674e73ff25333e6bbde820006f5be2e3a2f11e62`. Exact entry dry proof
`c66fffca668e49c5ba14da4faa4e49c7888625867b8c6e4d719a591f589c5ede`
reported no launch. Fixture ZIP 15873297881 independently matched
`d3cc385e49b4b2c9719eed940f6213e3c9d6d1f1a5b606cc9f38d8f508fbf428`;
joint synthetic duration 40.024788385s, 7 slots, 21 matches per product.

The GitHub runner adapter verifies event branch/repository/name,
the actual single-parent checkout, and the only added descriptor
read from the tracked event commit (not the working draft). It verifies
the bounded offline dry-proof ZIP and exact run/source, and implements
the fixed [create-reference API](https://docs.github.com/en/rest/git/refs#create-a-reference)
request for the scope lock only. It validates the fresh commit reference
response, never follows redirects and never retries ambiguous requests.
Tests mock network responses only. The offline workflow now uploads the
separate dry-proof JSON only after the test suite passes. Future dispatch
must also validate the producing workflow, first-attempt success and
official artifact digest before trusting that receipt. No real branch lock,
launch descriptor, or market run was created. After CI, attach a separate
dev-only workflow with no default arming and validate its plan before
considering the one approved public test. Revert this commit to remove
the adapter and its receipt step.

## Runner verification and dormant public workflow

Adapter run 47401915545/job 145282276288 passed 123 network-isolated
tests on `d07452f878c8085f3c76c34a0dc573f0bb8b40bf`.
The independent dry-proof ZIP 15875994933 matched
`9e0b3f5a7198166524b4c2de529ef1bf1c8709500300a324aec124d997216444`
and carried proof `73a239daaa11c1c1729d209f53e71e68b16e7e7e3a184a798c5f0d75f14512fb`.
The fixture ZIP 15878282475 independently matched
`c60a1c2b7ebc41cc2832f36532283f5bdc3ed674d639a14a858d9605747136da`.
No market run was enabled.

The dev-only one-shot workflow is dormant unless a new single-parent
push on the exact development branch adds the approval file and nothing
else. Its runner checks actual Git ancestry and fetches the successful
first-attempt offline workflow and official proof artifact for that exact
parent. It recomputes checkout, host and artifact proof, then performs
one create-only persistent reference claim before running. The Actions
token is never passed to the receiver. Only the sanitized qualification
receipt uploads; no raw records, work paths or credentials. Failure
reports the stage but does not retry. The workflow has no schedule,
dispatch button, production target, or ability to approve a 5-hour run.

No approval file is added in this commit. The next allowed transition is
to verify the offline CI and exact proof, confirm the existing one-time
scope, then add the approval descriptor alone when it is safe to arm.
Revert the development commit to disable the dormant workflow; never
delete a consumed reference to create another attempt.

## Public trial failed; preserve sanitized root-cause evidence

Dormant workflow run 47402869936 passed 126 tests on
`47507cf0145f3b4711ebf3cc39e9cac32a81e0fe`. The exact dry-proof ZIP
15878128781 and runtime proof
`d7f4389823fc8f66d9d75e173b0853f85c26e0b1bb86d34b2d9da2a85b03bace`
were validated before the one approved 1800s public attempt. The arming
commit `1d6c65319092dfc115dc1b2035b5abb05eda784d` added only the
descriptor; its create-once reference was successfully claimed.

Public run 47403518348/job 145287959911 **failed**. Its only artifact
15878467234 matched SHA-256
`b430c96bfbaba1440afd6fed844bdeac26d4737da6a54e18ea7d0e78efd15f56`;
CRC and the sole receipt verified. It reported `ATTEMPT_NOT_VERIFIED`
during `capture_and_verification` with only a broad `PolicyRejected`.
Both first-window loopback streams returned HTTP 200 and 41 versioned
state requests returned HTTP 200 over 20.03s of visible requests, but this
does not certify any full window, archive parity, or 30-minute capture.
The precise failure is unknown; the ephemeral raw/private logs are not
available and no inference should be promoted to confirmed root cause.

This change adds a bounded, allowlisted failure stage/code summary and
an optional summary of the private producer's terminal manifest. The
published diagnostics omit any session token, raw payload, filesystem path,
API token or arbitrary exception text. Missing or corrupt manifests stay
unavailable. It preserves existing constraints, does not erase the remote
claimed scope, and adds no live retry or fresh approval. Tests cover
representative fault chains, sanitization and absent/malformed evidence.
Next verify Linux and reproduce likely failure modes offline with the
new diagnostics. Revert this commit to remove the diagnostic surface;
do not reset the consumed scope.

## Verified diagnostic change and isolated failure matrix

Diagnostic run 47404119010/job 145290013894 passed 129 isolated tests
on `1b164441a25edc78ac26fe2b7e528dba72a6f8e9`. Its downloaded synthetic
aggregate ZIP 15877998335 matched SHA-256
`75d11b81a84486b22d3c07d0daeeb39081cbcb637e04d7836ba5ab463de68c01`;
joint witness 40.035537597s ready, seven slots and 21 exact states per
product. This validates the diagnostic code, not the failed market run.

The new offline matrix injects four distinct faults into a real isolated
synthetic producer/TAP/process path: a typed source sequence gap, ETH-only
staleness while BTC and heartbeats continue, premature TAP EOF, and
a bounded observer overrun. Each must publish its distinct allowlisted
reason, reject qualification and reap the entire process session within its
test budget. The workflow emits a separate bounded synthetic failure
receipt after CI success. No case retunes a tolerance or has permission
to contact Coinbase. These are controls, not evidence of the specific
cause of run 47403518348. Revert this test-only change to remove the
matrix; retain the earlier failed public record and consumed lock.

## Verified failure matrix and fault after two live-shaped SSE streams open

Fault-matrix run 47406950243/job 145299937444 passed 130 isolated tests
on `c914c925ebcb6e91fcf31b4d453d2e91d33439fe`. The downloaded synthetic
fault ZIP 15879058975 matched SHA-256
`d95873a3c2fb28c3b57ee08eac2ff953d6bda5b34962d922acb6d66575d2df38`.
All four controls yielded distinct reasons and reaped their sessions:
sequence gap 0.532s, ETH-only stale 4.270s, early EOF 0.316s, and TAP
byte overrun 0.315s. They do not identify the historical public failure.

The next regression injects a synthetic gap only when both real local
SSE streams have opened and each has served its first versioned HTTP
states. It requires the typed monitor rejection, empty child session,
no completed window, and post-fault snapshot 503 plus old version and
cursor 409 for **both** products. This more closely mirrors the observed
partial first window without replaying or claiming the missing real
fault. There are no configuration or threshold changes, credentials,
or retries of any kind. Next verify the CI evidence. Revert the test
commit to roll back the regression; leave the consumed public lock intact.

## Verified active-stream fail-closed proof; prepare a distinct approval slot

Active-window fault run 47407718494/job 145302622480 passed 131 isolated
tests on `522c6714c798153bb512e4ce0a33703beaf7ca93`. Both first-window
local SSE peers were active at injection, earlier prices and cursors
were revoked for both products, and the synthetic child was reaped.
No window or public capture was certified. Historical run 47403518348
remains failed with unknown underlying cause; no automatic retry is allowed.

The one-shot workflow now accepts only a newly added descriptor with the
scope digest in its filename, and validates that filename against the
document's scope ID. Its create-once ref still uses the same digest.
A new approved attempt can be reviewed without editing or deleting the
historical descriptor/reference. No new descriptor, reservation, or
capture is created by this code change. A subsequent live attempt
requires fresh authorization and exact successful CI for its parent.
Revert the development commit to remove this change; do not modify the
old approval or consumed reference.
