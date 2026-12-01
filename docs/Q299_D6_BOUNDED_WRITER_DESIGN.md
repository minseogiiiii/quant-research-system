# Q299-D6 bounded archive writer prototype

Original implementation inspired by:
- Kafka KAFKA-9693 https://issues.apache.org/jira/browse/KAFKA-9693
- Kafka pinned UnifiedLog.scala https://apache.googlesource.com/kafka/+/d0f3cf1f9fa53b7d8663ca23bf42b5c6847e07ab/core/src/main/scala/kafka/log/UnifiedLog.scala
- NATS persistence acknowledgement modes https://github.com/nats-io/nats-server/blob/main/server/stream.go
- Node backpressure https://github.com/nodejs/learn/blob/main/pages/modules/backpressuring-in-streams.md
- SQLite durability https://www.sqlite.org/atomiccommit.html

No upstream source copied, dependency added, production collector modified, or market I/O enabled. This is an isolated single-epoch synthetic prototype, not an integrated v20 archive. Original per-record bytes are kept; manifest schema is intentionally distinct and permanently ineligible for research. Worker preserves file fsync, rename, directory fsync, and manifest fsync/rename/directory fsync before sealed watermark advances. Append ACK and sealed ACK are distinct. Pending memory is bounded by records and bytes; runtime heap overhead not included in byte cap. Stall timeout, failure, overflow and sequence mismatch quarantine the whole prototype; no automatic resume or old epoch reuse. Worker termination is not host power-loss testing. Parent accepts only sequential ACK bound to submitted bytes and identity.

Deterministic actual filesystem tests include blocked worker intake independence, exact byte/sequence/hash parity, record and byte cap, bad sequence, actual statfs reserve, injected partial write, fsync and manifest failure, worker exit, pending timeout, bad hash, non-synthetic rejection. Injected fsync/manifest faults are not physical device failures. No claim of 100ms Q299 qualification; original dual-source observer, IPC, SSE, independent production replay, fault injection and original 36/36 gate are separate future integration obligations. A custom manifest cannot substitute for v20 replay fixtures. No deployment, main merge or five-hour run.
