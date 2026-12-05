# F6 synthetic end-to-end scoring and paired gates

This isolated development branch extends matched replay
`97d6ec2e0a3a7e167c71c9811cadcb19802ab0a4`. It reuses the exact synthetic
paired gate, bootstrap index implementation and tests from
`75f2c652018dbcebb330403ad72395f6df25018b`. Nothing is merged into a
canonical branch.

The runner takes only generated fixtures and computes scores, never taking
precomputed score receipts as input. It requires 30 ordered UTC dates and
BTC/ETH on each date. BASE and ADVERSE use the same source and grid across
both arms; each arm has its own starting cash. F7 independently reconciles
legacy return marks/cost accounting. The opt-in U2-D sidecar computes the
terminal cash return and maximum peak-to-trough loss divided by initial cash
on the regular pre-packet grid. Net fixed-units use nearest-even rounding;
drawdown rounds upward so anything above 2% cannot slip below the limit.
Unresolved positions or stale/missing grid marks yield no paired score.
Qualified no-trade sessions remain zero. All eight contrasts share the
date draws. Rollback consists of not combining this development branch:
the default U2-D receipt is unchanged and no existing workflow or live
policy is modified.

The synthetic fixture intentionally exercises spread/fee cost drag. Its
rejection is a check of the engine, not evidence about performance in a
market. There is no independent holdout, verified actual fee/latency
policy, risk authorization, approved real study, or confirmed executable
alpha. The next meaningful market gate is the separately authorized
one-time 30-minute diagnostic, not an automated 5-hour promotion.
