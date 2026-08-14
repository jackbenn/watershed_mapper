"""
Hydrological analysis: D8 flow routing, flow tree, depth/watershed
assignment, binary-lifting LCA, and river-distance computation.

All functions operate on flattened cell indices: cell (r, c) in an R×C
grid has index  i = r * C + c.
"""

import math
from collections import deque

import numpy as np

# ── D8 directions ────────────────────────────────────────────────────────────
# (row_delta, col_delta, edge_length)
_SQRT2 = math.sqrt(2)
_D8 = [
    (-1,  0, 1.0   ),  # N
    (-1, +1, _SQRT2),  # NE
    ( 0, +1, 1.0   ),  # E
    (+1, +1, _SQRT2),  # SE
    (+1,  0, 1.0   ),  # S
    (+1, -1, _SQRT2),  # SW
    ( 0, -1, 1.0   ),  # W
    (-1, -1, _SQRT2),  # NW
]


# ── Flow direction ────────────────────────────────────────────────────────────

def compute_flow(elevation: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    D8 flow-direction algorithm.

    For each interior cell, find the neighbour with the greatest downward
    slope (drop / distance).  Boundary cells and local minima are outlets
    (no downstream neighbour).

    Returns
    -------
    parent      : int32 array, shape (n,)  — flattened index of downstream
                  cell, or -1 for outlets
    edge_weight : float64 array, shape (n,) — length of edge to parent
                  (1.0 orthogonal, √2 diagonal); 0.0 for outlets
    """
    R, C = elevation.shape
    n = R * C
    parent      = np.full(n, -1, dtype=np.int32)
    edge_weight = np.zeros(n, dtype=np.float64)

    for r in range(R):
        for c in range(C):
            # Boundary cells are always outlets
            if r == 0 or r == R - 1 or c == 0 or c == C - 1:
                continue

            i = r * C + c
            best_slope = 0.0
            best_j     = -1
            best_w     = 1.0

            for dr, dc, w in _D8:
                nr, nc = r + dr, c + dc
                if 0 <= nr < R and 0 <= nc < C:
                    slope = (elevation[r, c] - elevation[nr, nc]) / w
                    if slope > best_slope:
                        best_slope = slope
                        best_j     = nr * C + nc
                        best_w     = w

            parent[i]      = best_j
            edge_weight[i] = best_w if best_j >= 0 else 0.0

    return parent, edge_weight


# ── Flow tree (BFS from outlets) ──────────────────────────────────────────────

def build_tree(
    parent: np.ndarray,
    edge_weight: np.ndarray,
    R: int,
    C: int,
) -> tuple[list[list[int]], np.ndarray, np.ndarray, np.ndarray]:
    """
    Build the flow forest and compute per-cell properties via BFS.

    Returns
    -------
    children       : list of lists — children[i] lists indices that flow into i
    dist_to_outlet : float64 array — total path length from cell to its outlet
    watershed      : int32 array  — index of the outlet this cell drains into
    tree_hop_depth : int32 array  — number of hops from cell to its outlet
    """
    n = R * C

    children: list[list[int]] = [[] for _ in range(n)]
    for i in range(n):
        p = parent[i]
        if p >= 0:
            children[p].append(i)

    dist_to_outlet = np.full(n, np.inf, dtype=np.float64)
    watershed      = np.full(n, -1,     dtype=np.int32)
    tree_hop_depth = np.full(n, -1,     dtype=np.int32)

    queue: deque[int] = deque()
    for i in range(n):
        if parent[i] == -1:          # outlet / root
            dist_to_outlet[i] = 0.0
            watershed[i]      = i
            tree_hop_depth[i] = 0
            queue.append(i)

    while queue:
        j = queue.popleft()
        for ch in children[j]:
            dist_to_outlet[ch] = dist_to_outlet[j] + edge_weight[ch]
            watershed[ch]      = watershed[j]
            tree_hop_depth[ch] = tree_hop_depth[j] + 1
            queue.append(ch)

    return children, dist_to_outlet, watershed, tree_hop_depth


# ── Binary-lifting LCA ────────────────────────────────────────────────────────

def build_lca_table(
    parent: np.ndarray,
    tree_hop_depth: np.ndarray,
) -> tuple[np.ndarray, int]:
    """
    Build the binary-lifting ancestor table.

    anc[k, i] = the ancestor of cell i that is exactly 2^k hops downstream
                (towards the outlet / root), or -1 if that goes past the root.

    Complexity: O(n log n) time and space.

    Returns
    -------
    anc : int32 array, shape (LOG, n)
    LOG : int — number of levels in the table
    """
    n = len(parent)
    max_depth = int(tree_hop_depth.max()) if n > 0 else 0
    LOG = max(1, max_depth.bit_length() + 1)

    anc = np.full((LOG, n), -1, dtype=np.int32)
    anc[0] = parent  # direct parent (-1 for roots)

    for k in range(1, LOG):
        for i in range(n):
            a = anc[k - 1, i]
            if a >= 0:
                anc[k, i] = anc[k - 1, a]
            # else stays -1

    return anc, LOG


def _lca(u: int, v: int, anc: np.ndarray, tree_hop_depth: np.ndarray, LOG: int) -> int:
    """
    Return the LCA of cells u and v (must be in the same watershed tree).

    Uses binary lifting: O(log n) per query.
    """
    # Ensure u is the deeper node (larger tree_hop_depth = farther from outlet)
    if tree_hop_depth[u] < tree_hop_depth[v]:
        u, v = v, u

    diff = int(tree_hop_depth[u]) - int(tree_hop_depth[v])

    # Lift u up to the same hop-depth as v
    for k in range(LOG):
        if (diff >> k) & 1:
            u = int(anc[k, u])

    if u == v:
        return u

    # Lift both until they share a common parent
    for k in range(LOG - 1, -1, -1):
        au, av = int(anc[k, u]), int(anc[k, v])
        if au != av:   # also handles the case where both are -1 (equal)
            u, v = au, av

    return int(anc[0, u])


# ── River distances for all 4-connected neighbour pairs ───────────────────────

def compute_river_distances(
    R: int,
    C: int,
    watershed: np.ndarray,
    dist_to_outlet: np.ndarray,
    anc: np.ndarray,
    tree_hop_depth: np.ndarray,
    LOG: int,
) -> tuple[np.ndarray, np.ndarray]:
    """
    For each pair of 4-connected grid neighbours, compute river distance.

    River distance between two cells in the same watershed:
        d(A, B) = dist_to_outlet[A] + dist_to_outlet[B]
                  − 2 × dist_to_outlet[LCA(A, B)]

    River distance between cells in different watersheds: ∞
    (these become the watershed-boundary lines in the rendering).

    Returns
    -------
    h_dist : float64 array, shape (R, C-1) — horizontal pair (r,c)↔(r,c+1)
    v_dist : float64 array, shape (R-1, C) — vertical pair   (r,c)↔(r+1,c)
    """
    h_dist = np.full((R, C - 1), np.inf, dtype=np.float64)
    v_dist = np.full((R - 1, C), np.inf, dtype=np.float64)

    for r in range(R):
        for c in range(C - 1):
            a = r * C + c
            b = r * C + (c + 1)
            if watershed[a] == watershed[b]:
                lca_node = _lca(a, b, anc, tree_hop_depth, LOG)
                h_dist[r, c] = (
                    dist_to_outlet[a] + dist_to_outlet[b]
                    - 2.0 * dist_to_outlet[lca_node]
                )

    for r in range(R - 1):
        for c in range(C):
            a = r * C + c
            b = (r + 1) * C + c
            if watershed[a] == watershed[b]:
                lca_node = _lca(a, b, anc, tree_hop_depth, LOG)
                v_dist[r, c] = (
                    dist_to_outlet[a] + dist_to_outlet[b]
                    - 2.0 * dist_to_outlet[lca_node]
                )

    return h_dist, v_dist


# ── Full pipeline ─────────────────────────────────────────────────────────────

def compute_all(elevation: np.ndarray) -> dict:
    """
    Run the complete hydrological pipeline on an elevation grid.

    Returns a dict containing all intermediate and final arrays.
    """
    R, C = elevation.shape

    parent, edge_weight = compute_flow(elevation)
    children, dist_to_outlet, watershed, tree_hop_depth = build_tree(
        parent, edge_weight, R, C
    )
    anc, LOG = build_lca_table(parent, tree_hop_depth)
    h_dist, v_dist = compute_river_distances(
        R, C, watershed, dist_to_outlet, anc, tree_hop_depth, LOG
    )

    return {
        'parent':         parent,
        'edge_weight':    edge_weight,
        'children':       children,
        'dist_to_outlet': dist_to_outlet,
        'watershed':      watershed,
        'tree_hop_depth': tree_hop_depth,
        'h_dist':         h_dist,
        'v_dist':         v_dist,
    }
