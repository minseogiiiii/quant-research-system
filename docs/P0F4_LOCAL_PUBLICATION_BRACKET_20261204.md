# Local availability bracket for exact gateway states

F3/F4 pair the exact state version and digest on HTTP, SSE and observer
paths. Their lease and window clocks bound session behavior but do not
measure publication of each state. Archives store the collector's receive
clock; the H13 catalog and receipt clocks record durable admission, not
completion of a model feature or a consumer's receipt. Do not infer either
from historical receiver timestamps.

This optional local diagnostic uses the unchanged v36 engine and gateway.
It uses the monotonic clock while the publisher still holds the reentrant
state lock, after the row was appended. Other threads cannot acquire the
lock to read the row before this marker. A reader then verifies an actual
SSE frame and exact version-pinned HTTP body on loopback, under the same
monotonic clock. The parsed frames provide upper observations; the true
release and when a typical reader would first fetch the state are not
estimated.

HTTP is requested after receipt of SSE, so this is not an HTTP-versus-SSE
latency benchmark. The diagnostic accepts only simulated sessions, refuses
invalid sequence/order evidence, caps itself at 256 marked versions,
revokes the simulated session on bound failure, and refuses brackets
after revocation. No network route beyond loopback, strategy code, external
timestamp calibration, production workflow changes, 30m approval file, or
historical record modification. The F4 verified runtime and its prior
one-time lock are unchanged.

Next real availability work requires an authorized source plus independently
matched monotonic consumer clocks and a separately instrumented feature
calculation completion. Do not insert the local bracket in the approval
workflow or use it as OOS evidence. Revert the development commit to roll
back.

22 local targeted tests and repository Ruff passed. Both synthetic products
matched their exact HTTP/SSE row; changed row bytes, clock reversal, and
revoked session or capacity exhaustion produced no receipt.
