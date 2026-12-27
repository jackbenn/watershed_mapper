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

Water links (WSHED-41)
----------------------
The tree leaves out two kinds of connection: the minor branch of a fork has
no upstream, and NHDPlus's shoreline chains can end against one another
(round an island) without being joined. These are added as links, and the
river distance becomes the shorter of the tree distance and a route through
one link.

River distance follows the water: two routes, each going downstream, to a
point where they meet. A fork link is one way, from each reach flowing into
the fork onto its minor branch, so water above a fork can go either way but
water below it cannot come back. A canal summit, where the water leaves in
both directions, is then a divide on its own. Shoreline links go both ways,
since the sea has no downstream. Only one link is used per distance.

The sea (WSHED-30)
------------------
Once water reaches the sea it can travel either way along it. The sea is the
set of reaches NHDPlus draws through salt water: Coastline reaches, and the
ArtificialPaths through any area polygon (a bay, a tidal strait, a wide
river) that touches a SeaOcean or BayInlet polygon. The East River, the
Harlem River and the lower Hudson are sea by this rule.

A second route is then measured: each reach down the tree to where it first
enters the sea, plus the shortest path between those two points over the sea
reaches, every tree edge and link among them taken both ways. The river
distance is the shorter of the two routes. In a tree the path between two
points is unique, so the sea route differs from the tree's only where links
close a loop: round an island, or out through the Narrows and back in
through Hell Gate. The sea route still follows water, never land, so
watersheds either side of an isthmus stay far apart.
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


MIN_GAIN_KM = 5.0


def _ends(g):
    """First and last coordinates of a (multi)linestring."""
    gs = list(g.geoms) if g.geom_type.startswith("Multi") else [g]
    return gs[0].coords[0], gs[-1].coords[-1]


def _reach_lengths(flowlines: "gpd.GeoDataFrame", net: dict) -> np.ndarray:
    """Each reach's length (km) as the tree charges it, sink gaps included."""
    parent, dist = net["parent"], net["dist_to_outlet"]
    length = np.zeros(len(parent))
    child = parent >= 0
    length[child] = dist[child] - dist[parent[child]]
    roots = np.flatnonzero(~child)
    roots = roots[roots < net["n_drawn"]]
    fl_len = flowlines["lengthkm"].to_numpy(dtype=np.float64)
    length[roots] = np.nan_to_num(fl_len[roots])
    return length


def _coast_joins(flowlines: "gpd.GeoDataFrame", parent: np.ndarray) -> list[tuple[int, int]]:
    """
    (end, start) pairs: a Coastline chain's last reach and a Coastline reach
    starting where it ends.
    """
    if "ftype" not in flowlines.columns:
        return []
    coast = np.flatnonzero(flowlines["ftype"].fillna("").to_numpy().astype(str) == "Coastline")
    geoms = flowlines.geometry.to_numpy()
    nd = 5 if flowlines.crs is None or flowlines.crs.is_geographic else 0

    def _key(pt):
        return (round(pt[0], nd), round(pt[1], nd))

    starts: dict[tuple, list[int]] = {}
    for i in coast:
        starts.setdefault(_key(_ends(geoms[i])[0]), []).append(int(i))
    joins = []
    for i in coast:
        if parent[i] >= 0:
            continue
        for h in starts.get(_key(_ends(geoms[i])[1]), []):
            if h != i:
                joins.append((int(i), h))
    return joins


def find_links(
    flowlines: "gpd.GeoDataFrame",
    forks: "Optional[pd.DataFrame]",
    net: dict,
) -> dict:
    """
    The water links the tree leaves out (see the module docstring).

    Fork links run from each reach f flowing into a fork to the fork's minor
    branch m, with f's length (the tree charges f's length to reach the main
    branch too). Shoreline links join a Coastline chain's last reach to a
    Coastline reach starting where it ends, with that reach's length.

    A link (a, b, w) can shorten a distance by at most tree(a, b) − w, so
    links that would save less than MIN_GAIN_KM are dropped: most forks are
    braids that rejoin within a few km.

    Returns dict with keys:
        all      : list of (a, b, length) — every link before dropping; the
                   first n_one_way are fork links, the rest shoreline joins
        n_one_way: int
        reg      : dict[int, list[(int, float)]] — for each reach where a
                   route may take a link, the (far end, length) pairs
        nxt      : int64 array — the nearest reach at or downstream of each
                   reach that is in reg, or -1
        forks    : int — fork links kept
        coast    : int — shoreline links kept
        dropped  : int — links dropped as saving under MIN_GAIN_KM
    """
    c2i, parent = net["comid_to_idx"], net["parent"]
    n = len(parent)
    length = _reach_lengths(flowlines, net)

    one_way: list[tuple[int, int, float]] = []
    if forks is not None and len(forks):
        for m, f in zip(forks["comid"], forks["upcomid"]):
            m, f = c2i.get(int(m)), c2i.get(int(f))
            if m is not None and f is not None and m != f:
                one_way.append((f, m, length[f]))

    two_way = [(i, h, length[h]) for i, h in _coast_joins(flowlines, parent)]

    links = one_way + two_way
    keep = np.ones(len(links), dtype=bool)
    if links:
        a = np.array([l[0] for l in links])
        b = np.array([l[1] for l in links])
        w = np.array([l[2] for l in links])
        keep = tree_distances(a, b, net) - w >= MIN_GAIN_KM

    reg: dict[int, list[tuple[int, float]]] = {}
    for k, (a, b, w) in enumerate(links):
        if not keep[k]:
            continue
        reg.setdefault(a, []).append((b, w))
        if k >= len(one_way):
            reg.setdefault(b, []).append((a, w))

    # Nearest registered reach at or below each reach, in order of hop depth.
    nxt = np.full(n, -1, dtype=np.int64)
    depth = net["tree_hop_depth"]
    for i in np.argsort(depth, kind="stable"):
        if depth[i] < 0:
            continue
        nxt[i] = i if i in reg else (nxt[parent[i]] if parent[i] >= 0 else -1)

    n_fork = int(keep[:len(one_way)].sum())
    return {
        "all": links, "n_one_way": len(one_way),
        "reg": reg, "nxt": nxt, "forks": n_fork,
        "coast": int(keep[len(one_way):].sum()),
        "dropped": int((~keep).sum()),
    }


SEA_AREA_FTYPES = ("SeaOcean", "BayInlet")


def find_sea(
    flowlines: "gpd.GeoDataFrame",
    water: "Optional[gpd.GeoDataFrame]",
    parent: np.ndarray,
) -> tuple[np.ndarray, dict]:
    """
    Which reaches are sea (see the module docstring): Coastline reaches, the
    ArtificialPaths whose midpoint lies in an area polygon touching a
    SeaOcean or BayInlet polygon, and the reaches beyond the box that a
    Coastline chain flows on into.

    Returns (is_sea bool array over all reaches, counts by kind).
    """
    n_drawn = len(flowlines)
    sea = np.zeros(len(parent), dtype=bool)
    if "ftype" not in flowlines.columns:
        return sea, {"coast": 0, "tidal": 0, "beyond": 0}
    ftype = flowlines["ftype"].fillna("").to_numpy().astype(str)
    sea[:n_drawn] = ftype == "Coastline"
    n_coast = int(sea.sum())

    n_tidal = 0
    if water is not None and len(water) and "ftype" in water.columns:
        from shapely import STRtree

        wt = water["ftype"].fillna("").to_numpy().astype(str)
        polys = water.geometry.to_crs("EPSG:5070").to_numpy()
        is_sea = np.isin(wt, SEA_AREA_FTYPES)
        if is_sea.any():
            tree = STRtree(polys)
            touching = np.zeros(len(polys), dtype=bool)
            touching[is_sea] = True
            for k in np.flatnonzero(is_sea):
                touching[tree.query(polys[k], predicate="intersects")] = True
            # Lakes are waterbodies, not areas; only areas carry these ftypes.
            touching &= np.isin(wt, SEA_AREA_FTYPES + ("StreamRiver",))
            art = np.flatnonzero(ftype == "ArtificialPath")
            if len(art):
                mids = flowlines.geometry.iloc[art].to_crs("EPSG:5070").interpolate(0.5, normalized=True)
                area_tree = STRtree(polys[touching])
                hit, _ = area_tree.query(mids.to_numpy(), predicate="within")
                inside = art[np.unique(hit)]
                n_tidal = int((~sea[inside]).sum())
                sea[inside] = True

    n_beyond = 0
    for i in np.flatnonzero(ftype == "Coastline"):
        p = parent[i]
        while p >= n_drawn and not sea[p]:
            sea[p] = True
            n_beyond += 1
            p = parent[p]
    return sea, {"coast": n_coast, "tidal": n_tidal, "beyond": n_beyond}


def build_sea(
    flowlines: "gpd.GeoDataFrame",
    water: "Optional[gpd.GeoDataFrame]",
    net: dict,
) -> dict:
    """
    The sea graph and each reach's way into it (see the module docstring).

    Nodes are the sea reaches; edges are tree edges between two of them and
    every link (fork or shoreline join, before dropping) between two of them,
    all two-way. As in the tree, a node stands for the top of its reach.

    Returns dict with keys:
        graph  : scipy csr_matrix over sea nodes, symmetric
        node   : int64 array — for each reach, its sea node, or -1
        entry  : int64 array — for each reach, the sea node where its route
                 down the tree first enters the sea, or -1
        counts : dict — reaches by kind, and edges
    """
    from scipy.sparse import csr_matrix

    parent, dist, depth = net["parent"], net["dist_to_outlet"], net["tree_hop_depth"]
    n = len(parent)
    is_sea, counts = find_sea(flowlines, water, parent)
    idx = np.flatnonzero(is_sea)
    node = np.full(n, -1, dtype=np.int64)
    node[idx] = np.arange(len(idx))

    length = _reach_lengths(flowlines, net)
    w: dict[tuple[int, int], float] = {}

    def _add(a: int, b: int, x: float) -> None:
        if a == b:
            return
        key = (min(a, b), max(a, b))
        if x < w.get(key, np.inf):
            w[key] = x

    for i in idx:
        p = parent[i]
        if p >= 0 and is_sea[p]:
            _add(int(node[i]), int(node[p]), length[i])
    links = net.get("links") or {}
    for a, b, x in links.get("all", []):
        if is_sea[a] and is_sea[b]:
            _add(int(node[a]), int(node[b]), x)
    m = len(idx)
    if w:
        k = np.array(list(w.keys()))
        x = np.array(list(w.values()))
        # A zero weight would read as no edge; keep it tiny instead.
        x = np.maximum(x, 1e-9)
        graph = csr_matrix(
            (np.concatenate([x, x]), (np.concatenate([k[:, 0], k[:, 1]]), np.concatenate([k[:, 1], k[:, 0]]))),
            shape=(m, m),
        )
    else:
        graph = csr_matrix((m, m))

    entry = np.full(n, -1, dtype=np.int64)
    for i in np.argsort(depth, kind="stable"):
        if depth[i] < 0:
            continue
        entry[i] = node[i] if is_sea[i] else (entry[parent[i]] if parent[i] >= 0 else -1)

    counts["edges"] = len(w)
    return {"graph": graph, "node": node, "entry": entry, "idx": idx, "counts": counts}


SEA_CHUNK = 256


def sea_distances(a: np.ndarray, b: np.ndarray, best: np.ndarray, net: dict) -> np.ndarray:
    """
    For each pair, the shorter of best and the route through the sea: each
    reach down the tree to its sea entry, plus the shortest path between the
    two entries over the sea graph.
    """
    from scipy.sparse.csgraph import dijkstra

    sea = net.get("sea")
    best = best.copy()
    if sea is None or sea["graph"].shape[0] == 0 or not len(a):
        return best
    entry, idx, dist = sea["entry"], sea["idx"], net["dist_to_outlet"]
    ea, eb = entry[a], entry[b]
    ok = (ea >= 0) & (eb >= 0) & (ea != eb)
    land = np.full(len(a), np.inf)
    land[ok] = (dist[a[ok]] - dist[idx[ea[ok]]]) + (dist[b[ok]] - dist[idx[eb[ok]]])
    rows = np.flatnonzero(ok & (land < best))
    if not len(rows):
        return best
    src = np.unique(ea[rows])
    pos = np.searchsorted(src, ea[rows])
    for s0 in range(0, len(src), SEA_CHUNK):
        chunk = src[s0:s0 + SEA_CHUNK]
        sel = (pos >= s0) & (pos < s0 + len(chunk))
        r = rows[sel]
        limit = float(np.max(best[r] - land[r]))
        if not np.isfinite(limit):
            limit = np.inf
        d = dijkstra(sea["graph"], directed=False, indices=chunk, limit=limit)
        via = land[r] + d[pos[sel] - s0, eb[r]]
        best[r] = np.minimum(best[r], via)
    return best


def build_network(
    flowlines: "gpd.GeoDataFrame",
    attach_sinks: bool = True,
    downstream: "Optional[pd.DataFrame]" = None,
    forks: "Optional[pd.DataFrame]" = None,
    water: "Optional[gpd.GeoDataFrame]" = None,
    orphans: "Optional[pd.DataFrame]" = None,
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
    forks        : rows (comid, upcomid) from forks.csv: each minor branch
                   of a fork and a reach flowing into it (WSHED-41). Without
                   it only shoreline links are added.
    water        : waterbodies and areas (ftype column), to find the sea
                   (WSHED-30). Without it only Coastline reaches are sea.
    orphans      : rows (comid, tocomid, lengthkm) for the catchments with
                   no flowline (WSHED-40; see orphans.py). They come after
                   the downstream reaches in index order, and like them have
                   no geometry; tocomid 0 makes an orphan its own outlet.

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
                        rest come from downstream, then the orphans
        n_orphans     : int — the last n_orphans reaches are orphans
        links         : dict from find_links
        sea           : dict from build_sea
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

    n_orphans = 0
    if orphans is not None and len(orphans):
        orphans = orphans[~orphans["comid"].isin(comid_to_idx)]
        base = len(comids)
        comids = np.concatenate([comids, orphans["comid"].to_numpy(dtype=np.int64)])
        tocomids = np.concatenate([tocomids, orphans["tocomid"].to_numpy(dtype=np.int64)])
        lengths = np.concatenate([lengths, orphans["lengthkm"].to_numpy(dtype=np.float64)])
        for k, c in enumerate(orphans["comid"]):
            comid_to_idx[int(c)] = base + k
        n_orphans = len(orphans)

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

    net = {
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
        "n_orphans":      n_orphans,
    }
    net["links"] = find_links(flowlines, forks, net)
    net["sea"] = build_sea(flowlines, water, net)
    return net


def _lca_many(u: np.ndarray, v: np.ndarray, net: dict) -> np.ndarray:
    """_lca over arrays of pairs (each pair in one watershed tree)."""
    anc, depth, LOG = net["anc"], net["tree_hop_depth"], net["LOG"]
    u, v = u.astype(np.int64), v.astype(np.int64)
    swap = depth[u] < depth[v]
    u, v = np.where(swap, v, u), np.where(swap, u, v)
    diff = depth[u] - depth[v]
    for k in range(LOG):
        m = ((diff >> k) & 1).astype(bool)
        u[m] = anc[k, u[m]]
    for k in range(LOG - 1, -1, -1):
        au, av = anc[k, u], anc[k, v]
        m = au != av
        u[m], v[m] = au[m], av[m]
    return np.where(u == v, u, anc[0, u])


def tree_distances(a: np.ndarray, b: np.ndarray, net: dict) -> np.ndarray:
    """Distance (km) through the tree alone for each pair; inf across watersheds."""
    a, b = np.asarray(a, dtype=np.int64), np.asarray(b, dtype=np.int64)
    dist, ws = net["dist_to_outlet"], net["watershed"]
    d = np.full(len(a), np.inf)
    same = ws[a] == ws[b]
    if same.any():
        aa, bb = a[same], b[same]
        d[same] = dist[aa] + dist[bb] - 2.0 * dist[_lca_many(aa, bb, net)]
    return d


def river_distances(a: np.ndarray, b: np.ndarray, net: dict) -> np.ndarray:
    """
    River distance (km) for each pair of reach indices: the shortest of the
    tree distance, a route through one water link, and a route through the
    sea (see the module docstring). inf if no route joins them.
    """
    a, b = np.asarray(a, dtype=np.int64), np.asarray(b, dtype=np.int64)
    return sea_distances(a, b, _link_distances(a, b, net), net)


def _link_distances(a: np.ndarray, b: np.ndarray, net: dict) -> np.ndarray:
    """The tree distance, or a route through one water link if shorter."""
    best = tree_distances(a, b, net)
    links = net.get("links")
    if not links or not links["reg"] or not len(a):
        return best

    reg, nxt = links["reg"], links["nxt"]
    dist, parent, ws = net["dist_to_outlet"], net["parent"], net["watershed"]
    rows, far, ends, cost = [], [], [], []
    for us, vs in ((a, b), (b, a)):
        # Walk each route downstream past the reaches where it may take a
        # link, while the distance so far is still under the best found.
        e = nxt[us]
        live = np.flatnonzero((e >= 0) & (dist[us] - dist[np.maximum(e, 0)] < best))
        for r in live:
            u, v, x = int(us[r]), int(vs[r]), int(e[r])
            while x >= 0:
                du = dist[u] - dist[x]
                if du >= best[r]:
                    break
                for o, w in reg[x]:
                    # A tree distance is never less than the difference in
                    # distance to the outlet.
                    if ws[o] == ws[v] and du + w + abs(dist[o] - dist[v]) < best[r]:
                        rows.append(r); far.append(o); ends.append(v); cost.append(du + w)
                p = parent[x]
                x = int(nxt[p]) if p >= 0 else -1
    if rows:
        via = np.asarray(cost) + tree_distances(np.asarray(far), np.asarray(ends), net)
        np.minimum.at(best, np.asarray(rows), via)
    return best


def river_distance(a: int, b: int, net: dict) -> float:
    """
    River distance (km) between reaches at indices a and b; see
    river_distances. inf (drawn as a full-width divide) if no route joins
    them.
    """
    return float(river_distances(np.array([a]), np.array([b]), net)[0])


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
    links = net.get("links")
    if links:
        print(
            f"Links: {links['forks']} fork branches, {links['coast']} shoreline joins "
            f"({links['dropped']} saving under {MIN_GAIN_KM:g} km dropped)",
            file=sys.stderr,
        )
    sea = net.get("sea")
    if sea:
        c = sea["counts"]
        print(
            f"Sea: {len(sea['idx'])} reaches ({c['coast']} shoreline, {c['tidal']} in "
            f"tidal areas, {c['beyond']} beyond the box), {c['edges']} two-way edges",
            file=sys.stderr,
        )
