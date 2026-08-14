"""Render a watershed map to a PNG file using matplotlib."""

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection


# ── Line-width mapping ────────────────────────────────────────────────────────

def _line_widths(
    distances: np.ndarray,
    threshold: float,
    scale: float,
    max_width: float,
) -> np.ndarray:
    """
    Map an array of river distances to line widths.

        width(d) = 0                                    if d < threshold
                 = max_width × (1 − exp(−(d−threshold)/scale))  otherwise

    np.inf distances (cross-watershed pairs) naturally evaluate to max_width
    since exp(−∞) = 0.
    """
    widths = np.zeros_like(distances, dtype=np.float64)
    mask = distances >= threshold
    x = (distances[mask] - threshold) / scale
    widths[mask] = max_width * (1.0 - np.exp(-x))
    return widths


def _auto_params(
    h_dist: np.ndarray,
    v_dist: np.ndarray,
) -> tuple[float, float]:
    """
    Choose threshold and scale automatically from the distribution of finite
    river distances.

    threshold = 25th percentile of finite distances
    scale     = chosen so that the median finite distance maps to 50% of
                max_width  (i.e. f(x) = 0.5  →  x = ln 2)
    """
    finite = np.concatenate([
        h_dist[np.isfinite(h_dist)].ravel(),
        v_dist[np.isfinite(v_dist)].ravel(),
    ])
    if len(finite) == 0:
        return 0.0, 1.0

    threshold = float(np.percentile(finite, 25))
    median    = float(np.median(finite))

    above = finite[finite > threshold]
    if len(above) == 0 or median <= threshold:
        scale = 1.0
    else:
        # 1 − exp(−(median − threshold) / scale) = 0.5
        # → scale = (median − threshold) / ln(2)
        scale = (median - threshold) / np.log(2.0)
        if scale <= 0.0:
            scale = 1.0

    return threshold, scale


# ── Main render function ──────────────────────────────────────────────────────

def render(
    elevation: np.ndarray,
    h_dist: np.ndarray,
    v_dist: np.ndarray,
    output_path: str,
    width_px: int = 800,
    height_px: int = 800,
    threshold: float | None = None,
    scale: float | None = None,
    max_width: float = 3.0,
    colormap: str = 'terrain',
) -> None:
    """
    Render the watershed map to a PNG.

    Parameters
    ----------
    elevation   : (R, C) elevation grid
    h_dist      : (R, C-1) river distances for horizontal neighbour pairs
    v_dist      : (R-1, C) river distances for vertical neighbour pairs
    output_path : destination PNG file path
    width_px / height_px : output image size in pixels
    threshold   : river distance below which lines are invisible (auto if None)
    scale       : controls how quickly lines reach max_width (auto if None)
    max_width   : maximum line width in points
    colormap    : matplotlib colormap name for the elevation background
    """
    R, C = elevation.shape

    auto_thr, auto_scl = _auto_params(h_dist, v_dist)
    if threshold is None:
        threshold = auto_thr
    if scale is None:
        scale = auto_scl

    dpi   = 100
    fig_w = width_px  / dpi
    fig_h = height_px / dpi

    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=dpi)
    ax.set_position([0, 0, 1, 1])   # fill the figure

    # ── Background: elevation colourmap ──────────────────────────────────
    ax.imshow(
        elevation,
        cmap=colormap,
        origin='upper',
        extent=[0.0, C, 0.0, R],
        aspect='auto',
        zorder=0,
    )

    # ── Build line segments ───────────────────────────────────────────────
    # Lines are drawn along the *shared edge* between two cells, not between
    # their centres. This makes them appear as dividing boundaries rather
    # than connections.
    #
    # Cell (r, c) occupies the rectangle x∈[c, c+1], y∈[R-r-1, R-r]
    # (row 0 at the top, row R-1 at the bottom).
    #
    # Horizontal pair (r,c)↔(r,c+1): shared edge is the VERTICAL segment
    #   at x = c+1, from y = R-r-1 to y = R-r.
    # Vertical pair (r,c)↔(r+1,c): shared edge is the HORIZONTAL segment
    #   at y = R-r-1, from x = c to x = c+1.

    segments: list = []
    widths:   list = []

    # Horizontal pairs: (r,c) ↔ (r, c+1)  →  vertical boundary at x = c+1
    hw = _line_widths(h_dist, threshold, scale, max_width)
    for r in range(R):
        for c in range(C - 1):
            w = hw[r, c]
            if w > 0.0:
                x = c + 1
                segments.append([(x, R - r - 1), (x, R - r)])
                widths.append(w)

    # Vertical pairs: (r,c) ↔ (r+1, c)  →  horizontal boundary at y = R-r-1
    vw = _line_widths(v_dist, threshold, scale, max_width)
    for r in range(R - 1):
        for c in range(C):
            w = vw[r, c]
            if w > 0.0:
                y = R - r - 1
                segments.append([(c, y), (c + 1, y)])
                widths.append(w)

    if segments:
        lc = LineCollection(
            segments,
            linewidths=widths,
            colors='black',
            zorder=1,
        )
        ax.add_collection(lc)

    ax.set_xlim(0, C)
    ax.set_ylim(0, R)
    ax.axis('off')

    fig.savefig(output_path, dpi=dpi)
    plt.close(fig)
