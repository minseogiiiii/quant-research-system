"""Deterministic forward-only timing comparator; no orders or outcome access."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from h5_experiment_registry import sha

VERSION = "f6_deterministic_timing_placebo_v1"
SEED = 20261204
PRODUCTS = ("BTC-USD", "ETH-USD")
EPOCH_SECONDS = 1800
ENTRY_STOP_SECONDS = 15
CALIBRATION_DAYS = 10
HASH_SPACE = 1 << 256


@dataclass(frozen=True)
class FrozenDensity:
    """Immutable counts from separate, predeclared calibration opportunities."""

    actionable_signals: int
    eligible_decisions: int

    def __post_init__(self):
        if not (
            type(self.actionable_signals) is int
            and type(self.eligible_decisions) is int
            and 0
            < self.actionable_signals
            <= self.eligible_decisions
            <= CALIBRATION_DAYS * (EPOCH_SECONDS - ENTRY_STOP_SECONDS)
        ):
            raise ValueError("F6_PLACEBO_CALIBRATION")

    @property
    def threshold(self):
        return self.actionable_signals * HASH_SPACE // self.eligible_decisions


def should_trigger(product, utc_day, grid_index, *, density, eligible):
    """Evaluate one eligible second of the fixed UTC study window.

    The caller must enforce the bound schedule, source/flatness/depth gates and
    write the density into the sealed plan first. This is not an order intent.
    """
    if product not in PRODUCTS or type(utc_day) is not str:
        raise ValueError("F6_PLACEBO_IDENTITY")
    try:
        day_ok = date.fromisoformat(utc_day).isoformat() == utc_day
    except ValueError:
        day_ok = False
    if not day_ok:
        raise ValueError("F6_PLACEBO_UTC_DAY")
    if not (
        type(grid_index) is int
        and 0 <= grid_index < EPOCH_SECONDS
        and type(density) is FrozenDensity
        and type(eligible) is bool
    ):
        raise ValueError("F6_PLACEBO_GRID")
    if not eligible or grid_index >= EPOCH_SECONDS - ENTRY_STOP_SECONDS:
        return False
    tick = int(sha([VERSION, SEED, product, utc_day, grid_index]), 16)
    return tick < density.threshold
