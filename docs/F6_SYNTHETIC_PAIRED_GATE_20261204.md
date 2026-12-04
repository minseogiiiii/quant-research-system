# Synthetic paired inference mechanics (F6)

This implements only the numeric and no-promotion checks from
`F6_PROSPECTIVE_FALSIFICATION_DRAFT_20261204.md` on a separate development branch.
It accepts explicit synthetic data only. There is no capture, order path,
strategy replay, market-data loader, real research admission, or H5 trial.

The existing H5 circular stationary-bootstrap RNG and index recurrence
have been extracted as a shared helper; its seeded results are unchanged.
The paired synthetic gate uses one resampled set of complete days for all
eight contrasts. A 30-day calendar must match exactly. The score and
drawdown inputs are fixed point (10^12 units). The 125th of 20,000
simulations is selected without interpolation; strict positivity must
hold for mean block lengths 3, 5, and 7. A missing/unqualified calendar or
failed dependence assumptions yields no confidence bounds. Excess
within-session drawdown, any nonpositive bound against cash or placebo
in the base/adverse cases, or a nonpositive point estimate cannot be
overridden by another result.

35 targeted tests and full repository Ruff passed locally. They cover an
independent scalar check of the seeded paths, the exact 124/125 order-statistic
cutoff, missing/reordered sessions, an adverse-case placebo tie, a breached
drawdown limit, and the original H5/Fincept numerical witness. The only
passing label is synthetic mechanics; the gate explicitly refuses
archive inputs and makes no statistical validity claim for nonstationary
market periods. No external data or existing holdout read. Roll back by
reverting this development commit.
