"""
Find spatially adjacent catchment pairs, extract their shared boundary geometry,
and compute river distances between them.

Steps
-----
1. Spatial index query (STRtree) to find catchment polygon pairs that share
   any boundary (predicate='touches').
2. Keep each pair once, with the lower comid on the left.
3. Extract shared boundary geometry via polygon boundary intersection, and
   merge its segments into whole lines.
4. Compute the river distance for each pair.

Waterbodies play no part here: borders running into a lake are kept whole,
and the renderer's lake fill, drawn over the lines, hides the part in water.

Result is a list of AdjEdge records. Steps 1 and 3 run on a thread pool:
shapely's vectorised functions release the GIL while GEOS works.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np


@dataclass
class AdjEdge:
    comid_a: int
    comid_b: int
    geom: object          # Shapely geometry — shared boundary line(s)
    river_dist: float     # km, or inf for cross-watershed pairs


# ── Main function ─────────────────────────────────────────────────────────────

def default_workers() -> int:
    """Worker threads for the adjacency build: one per core."""
    import os

    return os.cpu_count() or 1


def _map_chunks(fn, n: int, workers: int, desc: str, unit: str) -> list:
    """
    Apply fn to index chunks covering range(n), returning results in order.

    Shapely's vectorised functions release the GIL inside GEOS, so threads
    run them in parallel without copying geometries to other processes.
    One worker runs the chunks in turn in this thread.

    Progress goes to a tqdm bar on stderr, counted in items, as chunks
    finish. The bar is shown only when stderr is a terminal, so logs and
    pipes get no carriage-return noise.
    """
    import sys
    from tqdm import tqdm

    if n == 0:
        return [fn(np.arange(0))]
    # Several chunks per worker, so a slow chunk does not leave cores idle,
    # and enough in all for the bar to move smoothly.
    chunks = np.array_split(np.arange(n), min(n, max(64, workers * 8)))
    results: list = [None] * len(chunks)
    with tqdm(total=n, desc=f"  {desc}", unit=f" {unit}", unit_scale=True,
              file=sys.stderr, disable=None, leave=False) as bar:
        if workers <= 1:
            for i, ch in enumerate(chunks):
                results[i] = fn(ch)
                bar.update(len(ch))
            return results

        from concurrent.futures import ThreadPoolExecutor, as_completed

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = {ex.submit(fn, ch): i for i, ch in enumerate(chunks)}
            for fut in as_completed(futures):
                i = futures[fut]
                results[i] = fut.result()
                bar.update(len(chunks[i]))
    return results


def _shared_boundaries(boundaries: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """
    The shared boundary of each pair (boundaries[a[i]], boundaries[b[i]]).

    The intersection comes back as one 2-point segment per vertex pair, so
    the segments are joined into whole lines, letting the renderer smooth
    them. A border that touches at a point only merges to nothing: it is
    kept unmerged, since every edge counts toward the width percentiles.
    A pair whose intersection GEOS rejects gives None.
    """
    import shapely
    from shapely.errors import GEOSException

    try:
        shared = shapely.intersection(boundaries[a], boundaries[b])
    except GEOSException:
        # One bad pair fails the whole call; redo the chunk pair by pair.
        shared = np.empty(len(a), dtype=object)
        for i, (x, y) in enumerate(zip(a, b)):
            try:
                shared[i] = shapely.intersection(boundaries[x], boundaries[y])
            except GEOSException:
                shared[i] = None
    merged = shapely.line_merge(shared)
    use_merged = ~shapely.is_missing(merged) & ~shapely.is_empty(merged)
    return np.where(use_merged, merged, shared)


def build_adjacency(
    catchments: "gpd.GeoDataFrame",
    comid_to_idx: dict[int, int],
    net: dict,
    workers: int | None = None,
) -> list[AdjEdge]:
    """
    Build the list of adjacent catchment pairs with shared boundary geometry
    and river distances.

    Parameters
    ----------
    catchments        : GeoDataFrame with featureid (int) and geometry columns;
                        featureids are assumed unique
    comid_to_idx      : comid → network index mapping (from build_network)
    net               : network dict (from build_network)
    workers           : threads for the spatial query and the intersections
                        (default: one per core; 1 runs serially)

    Returns
    -------
    list of AdjEdge, ordered by (comid_a, comid_b)
    """
    import shapely
    from .network import river_distances

    if workers is None:
        workers = default_workers()

    # ── Filter catchments to those in the network ─────────────────────────
    cat = catchments[catchments["featureid"].isin(comid_to_idx)]
    fids = cat["featureid"].to_numpy().astype(np.int64)
    geoms = cat.geometry.to_numpy()

    # ── Spatial query: pairs that touch (share a boundary) ────────────────
    print(f"  Finding touching catchments ({workers} worker{'s' if workers != 1 else ''}) …",
          flush=True)
    tree = shapely.STRtree(geoms)

    def _touching(rows):
        q, t = tree.query(geoms[rows], predicate="touches")
        return rows[q], t

    found = _map_chunks(_touching, len(geoms), workers, "touching", "catchments")
    left = np.concatenate([f[0] for f in found])
    right = np.concatenate([f[1] for f in found])

    # Each pair is found from both sides: keep the one with the lower comid
    # on the left, in a fixed order whatever the worker count.
    keep = fids[left] < fids[right]
    left, right = left[keep], right[keep]
    order = np.lexsort((fids[right], fids[left]))
    left, right = left[order], right[order]
    print(f"  Found {len(left)} adjacent pairs.", flush=True)

    # ── Shared boundary geometry ──────────────────────────────────────────
    boundaries = shapely.boundary(geoms)
    shared = np.concatenate(_map_chunks(
        lambda p: _shared_boundaries(boundaries, left[p], right[p]),
        len(left), workers, "boundaries", "pairs",
    )) if len(left) else np.empty(0, dtype=object)

    # ── Build adjacency edges ─────────────────────────────────────────────
    edges: list[AdjEdge] = []
    for i in np.flatnonzero(~shapely.is_missing(shared) & ~shapely.is_empty(shared)):
        fid_a, fid_b = int(fids[left[i]]), int(fids[right[i]])
        edges.append(AdjEdge(comid_a=fid_a, comid_b=fid_b, geom=shared[i], river_dist=np.inf))
    recompute_distances(edges, net)

    print(f"  Built {len(edges)} adjacency edges.", flush=True)
    return edges


def recompute_distances(edges: list[AdjEdge], net: dict) -> None:
    """
    Set each edge's river_dist from net, in place.

    The cache stores edges keyed on the source files only, so distances that
    depend on render options (sink attachment) must be refreshed on load.
    """
    from .network import river_distances

    c2i = net["comid_to_idx"]
    a = np.fromiter((c2i[e.comid_a] for e in edges), dtype=np.int64, count=len(edges))
    b = np.fromiter((c2i[e.comid_b] for e in edges), dtype=np.int64, count=len(edges))
    for e, d in zip(edges, river_distances(a, b, net)):
        e.river_dist = float(d)


# ── Convenience: distance array for rendering ─────────────────────────────────

def distances_array(edges: list[AdjEdge]) -> np.ndarray:
    """Return a 1-D float array of river distances from the edge list."""
    return np.array([e.river_dist for e in edges], dtype=np.float64)


# ── Edge-list cache ───────────────────────────────────────────────────────────

# Bump when AdjEdge or build_adjacency changes in a way that alters its output,
# so caches written by older code are rebuilt rather than reused.
CACHE_VERSION = 3  # 3: shared boundaries line-merged
CACHE_FILENAME = "adjacency.pkl"
_SOURCE_FILES = ("flowlines.gpkg", "catchments.gpkg")


def cache_key(data_dir: str) -> str:
    """Hash of the source GeoPackages' contents and the cache format version."""
    import hashlib
    import os

    h = hashlib.sha256()
    h.update(f"v{CACHE_VERSION}".encode())
    for name in _SOURCE_FILES:
        path = os.path.join(data_dir, name)
        h.update(name.encode())
        if not os.path.exists(path):
            h.update(b"<missing>")
            continue
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest()


def load_edge_cache(data_dir: str, key: str) -> Optional[list[AdjEdge]]:
    """Return cached edges if the cache exists and matches key, else None."""
    import os
    import pickle

    path = os.path.join(data_dir, CACHE_FILENAME)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "rb") as f:
            payload = pickle.load(f)
    except Exception:
        return None
    if not isinstance(payload, dict) or payload.get("key") != key:
        return None
    return payload["edges"]


def save_edge_cache(data_dir: str, key: str, edges: list[AdjEdge]) -> None:
    """Write edges beside the source files, atomically."""
    import os
    import pickle

    path = os.path.join(data_dir, CACHE_FILENAME)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        pickle.dump({"key": key, "edges": edges}, f, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, path)
