"""Render a watershed map to a PNG file using matplotlib."""

from collections import defaultdict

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

        width(d) = 0                                         if d < threshold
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


# ── Chaikin corner-cutting ────────────────────────────────────────────────────
#
# Both variants work on a list of (x, y) points with a parallel list of
# per-point widths. Widths are interpolated along with positions so that
# the smooth curve still reflects the original line-weight data.

def _chaikin_open(pts: list, pt_widths: list, iterations: int) -> tuple[list, list]:
    """
    Chaikin's algorithm for an open polyline.
    Endpoints are kept fixed; interior corners are smoothed.
    """
    for _ in range(iterations):
        if len(pts) <= 2:
            break
        n = len(pts)
        new_pts = [pts[0]]
        new_w   = [pt_widths[0]]
        for i in range(n - 1):
            p0, p1 = pts[i], pts[i + 1]
            w0, w1 = pt_widths[i], pt_widths[i + 1]
            Q  = (0.75*p0[0] + 0.25*p1[0],  0.75*p0[1] + 0.25*p1[1])
            R  = (0.25*p0[0] + 0.75*p1[0],  0.25*p0[1] + 0.75*p1[1])
            wQ = 0.75*w0 + 0.25*w1
            wR = 0.25*w0 + 0.75*w1
            if i == n - 2:           # last segment: add Q then keep endpoint
                new_pts.append(Q);        new_w.append(wQ)
                new_pts.append(pts[-1]);  new_w.append(pt_widths[-1])
            elif i == 0:             # first segment: skip Q (near fixed start)
                new_pts.append(R);        new_w.append(wR)
            else:
                new_pts.append(Q);        new_w.append(wQ)
                new_pts.append(R);        new_w.append(wR)
        pts, pt_widths = new_pts, new_w
    return pts, pt_widths


def _chaikin_closed(pts: list, pt_widths: list, iterations: int) -> tuple[list, list]:
    """
    Chaikin's algorithm for a closed polyline (pts[0] == pts[-1]).
    All corners are smoothed uniformly; no fixed endpoints.
    """
    pts       = list(pts[:-1])       # drop repeated closing point
    pt_widths = list(pt_widths[:-1])
    for _ in range(iterations):
        n = len(pts)
        new_pts = []
        new_w   = []
        for i in range(n):
            p0, p1 = pts[i], pts[(i + 1) % n]
            w0, w1 = pt_widths[i], pt_widths[(i + 1) % n]
            new_pts += [
                (0.75*p0[0] + 0.25*p1[0],  0.75*p0[1] + 0.25*p1[1]),  # Q
                (0.25*p0[0] + 0.75*p1[0],  0.25*p0[1] + 0.75*p1[1]),  # R
            ]
            new_w += [0.75*w0 + 0.25*w1,  0.25*w0 + 0.75*w1]
        pts, pt_widths = new_pts, new_w
    pts.append(pts[0])               # re-close
    pt_widths.append(pt_widths[0])
    return pts, pt_widths


# ── Boundary path tracing ─────────────────────────────────────────────────────

def _build_paths(
    h_dist: np.ndarray,
    v_dist: np.ndarray,
    threshold: float,
    scale: float,
    max_width: float,
    R: int,
    C: int,
    smoothing: int = 2,
) -> tuple[list, list]:
    """
    Build boundary edges, trace connected polylines through the corner graph,
    apply Chaikin smoothing, and return (segments, widths) for LineCollection.

    Cell (r, c) occupies x∈[c, c+1], y∈[R-r-1, R-r] in figure coordinates.
    Boundary edges sit on the shared edge between two adjacent cells:
      • horizontal pair (r,c)↔(r,c+1)  →  vertical   edge at x = c+1
      • vertical   pair (r,c)↔(r+1,c)  →  horizontal edge at y = R-r-1

    Tracing connected polylines (rather than drawing each edge independently)
    lets Chaikin smoothing round staircase corners into smooth diagonals.
    """
    hw = _line_widths(h_dist, threshold, scale, max_width)
    vw = _line_widths(v_dist, threshold, scale, max_width)

    # ── Collect boundary edges ────────────────────────────────────────────
    edges: list[tuple] = []                  # (p1, p2, width)
    adj: dict = defaultdict(list)            # corner → [(other, width, edge_idx)]

    def add_edge(p1, p2, w):
        idx = len(edges)
        edges.append((p1, p2, w))
        adj[p1].append((p2, w, idx))
        adj[p2].append((p1, w, idx))

    for r in range(R):
        for c in range(C - 1):
            w = hw[r, c]
            if w > 0.0:
                add_edge((c + 1, R - r - 1), (c + 1, R - r), w)

    for r in range(R - 1):
        for c in range(C):
            w = vw[r, c]
            if w > 0.0:
                add_edge((c, R - r - 1), (c + 1, R - r - 1), w)

    if not edges:
        return [], []

    # ── Trace paths through the corner adjacency graph ────────────────────
    # Greedy DFS: at each step follow the unique unvisited edge; stop at dead
    # ends and junctions (degree ≠ 1 after removing visited edges).
    # Starting from degree-1 corners first ensures open-path endpoints are
    # correctly identified before interior degree-2 chains are entered.
    visited: set = set()
    raw_paths: list = []   # each entry: (pts, seg_widths)

    for corner in sorted(adj.keys(), key=lambda c: len(adj[c])):
        for (nb, w, eidx) in adj[corner]:
            if eidx in visited:
                continue
            pts        = [corner, nb]
            seg_widths = [w]
            visited.add(eidx)
            cur = nb
            while True:
                unvisited = [(n2, w2, ei) for n2, w2, ei in adj[cur]
                             if ei not in visited]
                if len(unvisited) != 1:
                    break          # junction or dead end — stop this path
                n2, w2, ei = unvisited[0]
                visited.add(ei)
                pts.append(n2)
                seg_widths.append(w2)
                cur = n2
            raw_paths.append((pts, seg_widths))

    # ── Smooth and emit LineCollection segments ───────────────────────────
    all_segs:   list = []
    all_widths: list = []

    for pts, seg_widths in raw_paths:
        # Convert per-segment widths to per-point widths for smooth interpolation
        n = len(seg_widths)
        if n == 1:
            pt_widths = [seg_widths[0], seg_widths[0]]
        else:
            pt_widths = [seg_widths[0]]
            for i in range(1, n):
                pt_widths.append(0.5 * (seg_widths[i - 1] + seg_widths[i]))
            pt_widths.append(seg_widths[-1])

        if smoothing > 0:
            is_closed = (pts[0] == pts[-1])
            smooth_fn = _chaikin_closed if is_closed else _chaikin_open
            pts, pt_widths = smooth_fn(pts, pt_widths, smoothing)

        for i in range(len(pts) - 1):
            all_segs.append([pts[i], pts[i + 1]])
            all_widths.append(0.5 * (pt_widths[i] + pt_widths[i + 1]))

    return all_segs, all_widths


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
    smoothing: int = 2,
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
    smoothing   : Chaikin iterations for boundary smoothing (0 = off, default 2)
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
    ax.set_position([0, 0, 1, 1])

    ax.imshow(
        elevation,
        cmap=colormap,
        origin='upper',
        extent=[0.0, C, 0.0, R],
        aspect='auto',
        zorder=0,
    )

    segments, widths = _build_paths(
        h_dist, v_dist, threshold, scale, max_width, R, C, smoothing
    )

    if segments:
        lc = LineCollection(segments, linewidths=widths, colors='black', zorder=1)
        ax.add_collection(lc)

    ax.set_xlim(0, C)
    ax.set_ylim(0, R)
    ax.axis('off')

    fig.savefig(output_path, dpi=dpi)
    plt.close(fig)
