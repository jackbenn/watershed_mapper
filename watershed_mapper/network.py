"""
Build a reach network from NHDPlus flowline topology and compute river distances.

The tree structure mirrors the D8 flow forest used in the raster pipeline:
each reach flows downstream to exactly one parent (tocomid), with terminal
outlets having no parent.  Binary-lifting LCA enables O(log n) river-distance
queries.

River distance formula (same as raster pipeline):
    d(A, B) = dist_to_outlet[A] + dist_to_outlet[B]
              − 2 × dist_to_outlet[LCA(A, B)]

where dist_to_outlet[i] is the cumulative downstream length (km) from reach i
to its outlet.
"""

from __future__ import annotations

from collections import deque

import numpy as np


# ── Binary-lifting LCA (copied verbatim from hydrology.py) ───────────────────

def build_lca_table(
    parent: np.ndarray,
    tree_hop_depth: np.ndarray,
) -> tuple[np.ndarray, int]:
    """
    Build the binary-lifting ancestor table.

    anc[k, i] = the ancestor of node i that is exactly 2^k hops downstream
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
    Return the LCA of nodes u and v (must be in the same watershed tree).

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


# ── Network construction ──────────────────────────────────────────────────────

def build_network(flowlines: "gpd.GeoDataFrame") -> dict:
    """
    Build the reach tree from NHDPlus flowline topology.

    Parameters
    ----------
    flowlines : GeoDataFrame with columns comid, tocomid, lengthkm

    Returns
    -------
    dict with keys:
        comid_to_idx  : dict[int, int] — comid → integer index
        idx_to_comid  : np.ndarray     — index → comid
        parent        : np.ndarray int32 — parent index, -1 for outlets
        dist_to_outlet: np.ndarray float64 — cumulative km to outlet
        watershed     : np.ndarray int32  — outlet index for each reach
        tree_hop_depth: np.ndarray int32  — hops from reach to outlet
        anc           : np.ndarray int32, shape (LOG, n) — LCA table
        LOG           : int
    """
    # ── Index mapping ─────────────────────────────────────────────────────
    comids = flowlines["comid"].to_numpy(dtype=np.int64)
    n = len(comids)

    comid_to_idx: dict[int, int] = {int(c): i for i, c in enumerate(comids)}
    idx_to_comid = comids.astype(np.int64)

    # ── Parent array ──────────────────────────────────────────────────────
    tocomids = flowlines["tocomid"].to_numpy(dtype=np.int64)
    parent = np.full(n, -1, dtype=np.int32)

    for i, tc in enumerate(tocomids):
        tc = int(tc)
        if tc != 0 and tc in comid_to_idx:
            parent[i] = comid_to_idx[tc]
        # tc == 0 or tc not in network → terminal outlet → parent stays -1

    # ── Children list (reverse edges) ────────────────────────────────────
    children: list[list[int]] = [[] for _ in range(n)]
    for i in range(n):
        p = parent[i]
        if p >= 0:
            children[p].append(i)

    # ── BFS from outlets ─────────────────────────────────────────────────
    lengths = flowlines["lengthkm"].to_numpy(dtype=np.float64)

    dist_to_outlet = np.full(n, np.inf, dtype=np.float64)
    watershed      = np.full(n, -1,     dtype=np.int32)
    tree_hop_depth = np.full(n, -1,     dtype=np.int32)

    queue: deque[int] = deque()
    for i in range(n):
        if parent[i] == -1:
            dist_to_outlet[i] = 0.0
            watershed[i]      = i
            tree_hop_depth[i] = 0
            queue.append(i)

    while queue:
        j = queue.popleft()
        for ch in children[j]:
            dist_to_outlet[ch] = dist_to_outlet[j] + lengths[ch]
            watershed[ch]      = watershed[j]
            tree_hop_depth[ch] = tree_hop_depth[j] + 1
            queue.append(ch)

    # ── LCA table ─────────────────────────────────────────────────────────
    anc, LOG = build_lca_table(parent, tree_hop_depth)

    return {
        "comid_to_idx":   comid_to_idx,
        "idx_to_comid":   idx_to_comid,
        "parent":         parent,
        "dist_to_outlet": dist_to_outlet,
        "watershed":      watershed,
        "tree_hop_depth": tree_hop_depth,
        "anc":            anc,
        "LOG":            LOG,
    }


def river_distance(a: int, b: int, net: dict) -> float:
    """
    River distance (km) between reaches at indices a and b.

    Returns inf if the reaches are in different watersheds (different outlets),
    which causes them to be rendered as watershed-boundary lines.
    """
    if net["watershed"][a] != net["watershed"][b]:
        return float("inf")

    lca = _lca(a, b, net["anc"], net["tree_hop_depth"], net["LOG"])
    return (
        net["dist_to_outlet"][a]
        + net["dist_to_outlet"][b]
        - 2.0 * net["dist_to_outlet"][lca]
    )


def print_stats(net: dict) -> None:
    """Print basic network statistics to stderr."""
    import sys

    n = len(net["parent"])
    n_outlets = int((net["parent"] == -1).sum())
    finite_depths = net["tree_hop_depth"][net["tree_hop_depth"] >= 0]
    max_depth = int(finite_depths.max()) if len(finite_depths) > 0 else 0

    print(
        f"Network: {n} reaches, {n_outlets} outlets, "
        f"max hop-depth {max_depth}, LOG={net['LOG']}",
        file=sys.stderr,
    )
