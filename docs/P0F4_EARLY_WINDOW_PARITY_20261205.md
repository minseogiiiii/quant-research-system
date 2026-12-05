# F4: verify each drained window before opening the next one

The original coordinator validated publisher/HTTP/SSE parity for all seven
windows only after it had collected them. A discrepancy in a completed window
could therefore remain unnoticed through later windows. It was still rejected
by the final check. Now each drained window must join an exact contiguous prefix
before the next window is opened. The prefix uses the same timing, session,
source health, two-product, version anchors, and per-row equality rules,
including the next scheduled slot's original drain cutoff. Its counts cannot
qualify a capture, and full seven-window, EOF, archive and supervisor gates
are unchanged. The specific parity error is now retained in sanitized failures.

The synthetic failure case waits for six verified windows and two active peers
in the seventh, before emitting a duplicate ETH snapshot. The active session
must be revoked for both products, the incomplete last window must not count
toward qualification, and the private sealed archive must retain the rejected
packet separately. Three existing readers check archive integrity and that
quarantined data cannot be admitted. The isolated positive seven-window
fixture must still pass. Discard this branch to roll back.

This fixes a diagnosis delay, not the cause of the real duplicate. No live
branch or approval descriptor changed, no capture was launched, and no
long-run or trading permission was requested.
