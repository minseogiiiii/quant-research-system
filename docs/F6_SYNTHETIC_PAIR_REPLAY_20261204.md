# Synthetic matched-depth replay of F6 and the timing placebo

The default F6/F7/U2-D path is unchanged. The opt-in entry decision hook sees
only a currently eligible grid decision; it cannot bypass the existing
strict-before-packet features, quote depth, latency, costs, or terminal
inventory witnesses. This fixture instantiates separate synthetic starting
cash and inventory for each rule and cost case. It never combines BTC and
ETH capital. A common calendar and the last-15-second no-entry rule apply
to both arms. The two cost cases intentionally use fixed dummy assumptions
from the draft, not validated fee/latency estimates.

Both rules used the same synthetic input digest and exact one-second grid,
reused the actual F6 depth and F7 accounting, and independently reconciled
both modeled cost paths. A successful no-trade arm returns starting cash
and zero costs. An unresolved position or missing held mark yields no
cash/return score for that arm and marks the pair inconclusive. No
last-tick liquidation. Completed arms do not fill in missing ones.

30 local tests and repository Ruff passed, including separate BTC and ETH
synthetic books, worse synthetic costs, identical source/grid, no trade,
missing exit, late-entry boundary, incomplete calendar, and rejection of
externally tagged archive input. No raw files are read by this entry point;
the caller must use generated fixtures, not relabel market data. No test
assumes current taker fees or observed latency. No live capture, divided
portfolio claim, holdout use, preregistration, or research promotion.
Roll back by reverting this separate development commit.
