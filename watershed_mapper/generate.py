"""Fractal terrain generation via the diamond-square algorithm."""

import numpy as np


def _next_diamond_square_size(n: int) -> int:
    """Return the smallest value of the form 2^k + 1 that is >= n."""
    k = 0
    while (1 << k) + 1 < n:
        k += 1
    return (1 << k) + 1


def generate(
    size: int,
    seed: int | None = None,
    roughness: float = 0.5,
) -> np.ndarray:
    """
    Generate fractal terrain on a square grid using the diamond-square
    algorithm.

    Parameters
    ----------
    size      : requested grid side length; silently rounded up to 2^k + 1
    seed      : integer RNG seed for reproducibility (None = random)
    roughness : controls fractal dimension.  At each refinement level the
                perturbation scale is multiplied by 2^(roughness−1).
                0.0 = smooth (standard Brownian, scale halves each level);
                1.0 = scale-invariant (noise equal at all levels, very rough);
                >1.0 = fine-scale noise dominates, extremely jagged.
                Negative values produce very smooth terrain.
                Default 0.5 gives typical mountain-like fractal terrain.

    Returns
    -------
    2-D float64 numpy array shaped (N, N) with values in [0, 1],
    where N is the actual (possibly rounded-up) grid size.
    """
    N = _next_diamond_square_size(size)
    rng = np.random.default_rng(seed)
    grid = np.zeros((N, N), dtype=np.float64)

    # Seed the four corners
    grid[0,   0  ] = rng.uniform(0, 1)
    grid[0,   N-1] = rng.uniform(0, 1)
    grid[N-1, 0  ] = rng.uniform(0, 1)
    grid[N-1, N-1] = rng.uniform(0, 1)

    step = N - 1
    scale = 1.0

    while step > 1:
        half = step // 2

        # ── Diamond step ──────────────────────────────────────────────────
        # For each step×step square, set its centre to the average of
        # its four corners plus a random offset.
        for r in range(0, N - 1, step):
            for c in range(0, N - 1, step):
                avg = (
                    grid[r,        c       ]
                    + grid[r,        c + step]
                    + grid[r + step, c       ]
                    + grid[r + step, c + step]
                ) / 4.0
                grid[r + half, c + half] = avg + rng.uniform(-scale, scale)

        # ── Square step ───────────────────────────────────────────────────
        # Fill edge midpoints.  At resolution `half`, a point (r, c) is an
        # edge midpoint iff (r//half + c//half) is odd.
        for r in range(0, N, half):
            for c in range(0, N, half):
                if (r // half + c // half) % 2 == 0:
                    continue  # already set (corner or diamond centre)
                neighbors: list[float] = []
                if r - half >= 0:
                    neighbors.append(grid[r - half, c])
                if r + half < N:
                    neighbors.append(grid[r + half, c])
                if c - half >= 0:
                    neighbors.append(grid[r, c - half])
                if c + half < N:
                    neighbors.append(grid[r, c + half])
                grid[r, c] = float(np.mean(neighbors)) + rng.uniform(-scale, scale)

        scale *= 2.0 ** (roughness - 1.0)
        step = half

    # Normalise to [0, 1]
    lo, hi = grid.min(), grid.max()
    if hi > lo:
        grid = (grid - lo) / (hi - lo)
    return grid


def actual_size(requested: int) -> int:
    """Return the grid size that will be used for a given --size request."""
    return _next_diamond_square_size(requested)
