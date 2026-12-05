"""Seeded circular stationary-bootstrap index paths for existing research witnesses."""

from __future__ import annotations

import numpy as np

MAX_CELLS = 1_000_000


def stationary_indices(n, sims, horizon, seed, block):
    if not (
        all(type(x) is int for x in (n, sims, horizon, seed, block))
        and 0 < n <= MAX_CELLS
        and sims > 0
        and horizon > 0
        and sims * horizon <= MAX_CELLS
        and 0 <= seed < 2**32
        and 1 <= block <= n
    ):
        raise ValueError("STATIONARY_INDEX_BOUNDS")
    rng = np.random.default_rng(seed)
    restart = rng.random((sims, horizon)) < 1 / block
    starts = rng.integers(0, n, size=(sims, horizon))
    paths = np.empty_like(starts)
    paths[:, 0] = starts[:, 0]
    for j in range(1, horizon):
        paths[:, j] = np.where(restart[:, j], starts[:, j], (paths[:, j - 1] + 1) % n)
    return paths
