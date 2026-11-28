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

def _traverse(parent: np.ndarray, lengths: np.ndarray) -> tuple:
    """BFS from the outlets: (dist_to_outlet, watershed, tree_hop_depth)."""
    n = len(parent)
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

    return dist_to_outlet, watershed, tree_hop_depth


SINK_COLUMNS = ("terminal", "ftype")
COAST_TOLERANCE_M = 200.0
MAX_GAP_KM = 50.0


def find_sink_attachments(
    flowlines: "gpd.GeoDataFrame",
    parent: np.ndarray,
    watershed: np.ndarray,
) -> dict:
    """
    Choose where each interior sink drains to (WSHED-29).

    An interior sink is an outlet that NHDPlus marks terminal (no downstream
    reach at all), as opposed to a river cut off at the fetch-box edge. Each
    is attached to the nearest reach outside its own tree, measured from the
    downstream end of its terminal reach; the straight-line gap is added to
    the terminal reach's length.

    Coastline terminals (the ends of NHDPlus's shoreline chains) are never
    attached. A terminal ending within COAST_TOLERANCE_M of a Coastline reach
    is a stream that reaches the sea but that NHDPlus did not route into the
    chain; it is joined to the nearest Coastline reach, as NHDPlus does for
    other rivers, so it is measured along the shore like its neighbours.

    Sinks are attached shortest gap first, and each must attach outside the
    group of trees already joined to it, so no cycle can form. A sink may
    attach to another sink, which then attaches onward.

    Returns dict with keys:
        attached : list of (sink_idx, target_idx, gap_km), including the
                   coastal joins
        coastal  : int — of those, streams joined to a shoreline chain
        sea      : int — Coastline terminals left alone
        no_target: int — sinks with no reach within MAX_GAP_KM
    """
    import heapq
    from shapely import STRtree, get_point

    geoms = flowlines.geometry.to_crs("EPSG:5070").to_numpy()
    terminal = flowlines["terminal"].to_numpy().astype(bool)
    ftype = flowlines["ftype"].fillna("").to_numpy().astype(str)

    coastal = np.flatnonzero(ftype == "Coastline")
    coast_tree = STRtree(geoms[coastal]) if len(coastal) else None
    tree = STRtree(geoms)

    def _outlet_point(g):
        last = g.geoms[-1] if g.geom_type.startswith("Multi") else g
        return get_point(last, -1)

    # Union-find over outlet indices: which trees are already joined.
    group = {}
    attached: list[tuple[int, int, float]] = []

    sinks: list[int] = []
    ends: dict[int, object] = {}
    n_sea = 0
    n_coastal = 0
    for i in np.flatnonzero((parent == -1) & terminal):
        i = int(i)
        if ftype[i] == "Coastline":
            n_sea += 1
            continue
        pt = _outlet_point(geoms[i])
        if coast_tree is not None:
            near = coastal[coast_tree.query(pt, predicate="dwithin", distance=COAST_TOLERANCE_M)]
            near = [int(c) for c in near if int(watershed[c]) != i]
            if near:
                d = [pt.distance(geoms[c]) for c in near]
                k = int(np.argmin(d))
                # A Coastline tree never attaches onward, so no cycle can form.
                group[i] = int(watershed[near[k]])
                attached.append((i, near[k], d[k] / 1000.0))
                n_coastal += 1
                continue
        sinks.append(i)
        ends[i] = pt

    def _find(x: int) -> int:
        while group.get(x, x) != x:
            group[x] = group.get(group[x], group[x])
            x = group[x]
        return x

    def _nearest_outside(i: int):
        """(gap_km, target) for the nearest reach not in sink i's group."""
        own = _find(i)
        r = 1000.0
        while r <= MAX_GAP_KM * 1000.0:
            cand = tree.query(ends[i], predicate="dwithin", distance=r)
            cand = [int(c) for c in cand if _find(int(watershed[c])) != own]
            if cand:
                d = [ends[i].distance(geoms[c]) for c in cand]
                k = int(np.argmin(d))
                return d[k] / 1000.0, cand[k]
            r *= 2
        return None

    heap = []
    for i in sinks:
        hit = _nearest_outside(i)
        if hit is not None:
            heap.append((hit[0], i, hit[1]))
    heapq.heapify(heap)
    n_no_target = len(sinks) - len(heap)

    while heap:
        gap, i, j = heapq.heappop(heap)
        if _find(int(watershed[j])) == _find(i):
            # Target joined this sink's group since it was chosen; look again.
            hit = _nearest_outside(i)
            if hit is None:
                n_no_target += 1
            else:
                heapq.heappush(heap, (hit[0], i, hit[1]))
            continue
        group[_find(i)] = _find(int(watershed[j]))
        attached.append((i, j, gap))

    return {
        "attached": attached, "coastal": n_coastal,
        "sea": n_sea, "no_target": n_no_target,
    }


def build_network(
    flowlines: "gpd.GeoDataFrame",
    attach_sinks: bool = True,
    downstream: "Optional[pd.DataFrame]" = None,
) -> dict:
    """
    Build the reach tree from NHDPlus flowline topology.

    Parameters
    ----------
    flowlines    : GeoDataFrame with columns comid, tocomid, lengthkm, and
                   (for sink attachment) terminal, ftype
    attach_sinks : join interior sinks to the nearest outside reach (see
                   find_sink_attachments). Skipped, with sinks reported as
                   None, if the flowlines lack the sink columns.
    downstream   : rows (comid, tocomid, lengthkm) from downstream.csv that
                   continue rivers leaving the box to their real terminals
                   (WSHED-28). Reaches it adds come after the flowlines in
                   index order, have no geometry and are never drawn.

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
        sinks         : dict from find_sink_attachments, or None if not run
        n_drawn       : int — reaches 0..n_drawn-1 are the flowlines; the
                        rest come from downstream
    """
    # ── Index mapping ─────────────────────────────────────────────────────
    comids = flowlines["comid"].to_numpy(dtype=np.int64)
    tocomids = flowlines["tocomid"].to_numpy(dtype=np.int64).copy()
    lengths = flowlines["lengthkm"].to_numpy(dtype=np.float64).copy()
    n_drawn = len(comids)

    comid_to_idx: dict[int, int] = {int(c): i for i, c in enumerate(comids)}

    if downstream is not None and len(downstream):
        inside = downstream["comid"].isin(comid_to_idx).to_numpy()
        for c, t in zip(downstream["comid"][inside], downstream["tocomid"][inside]):
            tocomids[comid_to_idx[int(c)]] = int(t)
        beyond = downstream[~inside]
        comids = np.concatenate([comids, beyond["comid"].to_numpy(dtype=np.int64)])
        tocomids = np.concatenate([tocomids, beyond["tocomid"].to_numpy(dtype=np.int64)])
        lengths = np.concatenate([lengths, beyond["lengthkm"].to_numpy(dtype=np.float64)])
        for k, c in enumerate(beyond["comid"]):
            comid_to_idx[int(c)] = n_drawn + k

    n = len(comids)
    idx_to_comid = comids.astype(np.int64)

    # ── Parent array ──────────────────────────────────────────────────────
    parent = np.full(n, -1, dtype=np.int32)

    for i, tc in enumerate(tocomids):
        tc = int(tc)
        if tc != 0 and tc in comid_to_idx:
            parent[i] = comid_to_idx[tc]
        # tc == 0 or tc not in network → terminal outlet → parent stays -1

    dist_to_outlet, watershed, tree_hop_depth = _traverse(parent, lengths)

    # ── Interior sinks ────────────────────────────────────────────────────
    sinks = None
    if attach_sinks and all(c in flowlines.columns for c in SINK_COLUMNS):
        # Only drawn reaches have geometry, so only they can be sinks or targets.
        sinks = find_sink_attachments(flowlines, parent[:n_drawn], watershed[:n_drawn])
        if sinks["attached"]:
            for i, j, gap in sinks["attached"]:
                parent[i] = j
                lengths[i] += gap
            dist_to_outlet, watershed, tree_hop_depth = _traverse(parent, lengths)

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
        "sinks":          sinks,
        "n_drawn":        n_drawn,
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

    n = net.get("n_drawn", len(net["parent"]))
    n_outlets = len(set(net["watershed"][:n].tolist()))
    finite_depths = net["tree_hop_depth"][net["tree_hop_depth"] >= 0]
    max_depth = int(finite_depths.max()) if len(finite_depths) > 0 else 0

    print(
        f"Network: {n} reaches, {n_outlets} outlets reached from them, "
        f"max hop-depth {max_depth}, LOG={net['LOG']}",
        file=sys.stderr,
    )
