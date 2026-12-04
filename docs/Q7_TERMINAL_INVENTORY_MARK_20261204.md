# Q7 terminal inventory mark (offline diagnostic)

The strict U2-D flat-at-final-grid requirement is unchanged. This sidecar is
opt-in and does not change archive ingestion, F6 strategy policy, trades,
realized roundtrip attribution, return series, or research admission.

Run the existing pinned F7 private-archive gate with `--terminal-mark`. Both
existing packet readers must agree on the complete result, including the
sidecar. Keep the resulting private JSON local. An eligible mark uses the
final scheduled pre-packet grid's fresh observed midpoint, strictly after the
final modeled fill timestamp; do not use an earlier mark or an end-of-file
snapshot as a substitute. An observed midpoint is not a liquidation quote,
execution price, or claim about hypothetical exit costs. The open position
basis includes simulated entry costs; open inventory, unrealized P&L and
closed-roundtrip P&L stay separate. If the last fill is at/after the last grid
or the terminal mark is stale or missing, suppress marked equity and
unrealized P&L instead of padding or manufacturing a fill.

## Evidence
- Local replay used the unchanged original Q7 SHA-256 already pinned in the
  repository. Both readers agreed. BTC: `FLAT_AT_FINAL_GRID`. ETH:
  `UNAVAILABLE_NO_GRID_AFTER_FINAL_FILL`; the last modeled fill occurred
  at or after the final observed grid. The existing ETH strict rejection
  remains the correct result, not missing-fee or loss evidence.
- After removing the new sidecar, the enriched JSON is exactly equal to the
  previously verified F7 receipt. Private enriched receipt SHA-256:
  `99573b05c4c6629b6b9a8e5ec17ba8e584aa58fd2841c8fde625368dc0cf326d`.
- 22 targeted local tests plus repository Ruff. Synthetic fixtures demonstrate
  a valid open mark and withhold end-of-file, tied-clock and stale marks.
  Source data and receipt contents are not published.
- Roll back by reverting the development commit; no registry or stored data
  migration. No live data capture, simulated terminal liquidation, OOS
  approval, trading authorization or alpha claim.
