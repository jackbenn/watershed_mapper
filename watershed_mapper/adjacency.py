"""
Find spatially adjacent catchment pairs, extract their shared boundary geometry,
and compute river distances between them.

Steps
-----
1. Spatial index join (R-tree backed) to find catchment polygon pairs that share
   any boundary (predicate='touches').
2. Filter self-joins and duplicates (keep pair where left_index < right_index).
3. Extract shared boundary geometry via polygon boundary intersection, and
   merge its segments into whole lines.
4. Compute river_distance for each pair.

Waterbodies play no part here: borders running into a lake are kept whole,
and the renderer's lake fill, drawn over the lines, hides the part in water.

Result is a list of AdjEdge namedtuples.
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

def build_adjacency(
    catchments: "gpd.GeoDataFrame",
    comid_to_idx: dict[int, int],
    net: dict,
) -> list[AdjEdge]:
    """
    Build the list of adjacent catchment pairs with shared boundary geometry
    and river distances.

    Parameters
    ----------
    catchments        : GeoDataFrame with featureid (int) and geometry columns
    comid_to_idx      : comid → network index mapping (from build_network)
    net               : network dict (from build_network)

    Returns
    -------
    list of AdjEdge
    """
    import geopandas as gpd
    import shapely
    from shapely.errors import TopologicalError
    from .network import river_distance

    # ── Filter catchments to those in the network ─────────────────────────
    cat = catchments.copy()
    cat = cat[cat["featureid"].isin(comid_to_idx)].reset_index(drop=True)
    # Keep integer positional index for sjoin (avoids duplicate-column error)

    # ── Geometry lookup by featureid ──────────────────────────────────────
    fid_to_geom = dict(zip(cat["featureid"].astype(int), cat["geometry"]))

    # ── Spatial join: find pairs that touch (share a boundary) ────────────
    print("  Running spatial join …", flush=True)
    joined = gpd.sjoin(cat, cat, predicate="touches", how="inner")

    # After sjoin: left featureid in "featureid", right in "featureid_right"
    # The index is the left row's positional index (integer)
    joined = joined.reset_index(drop=True)
    joined = joined.rename(
        columns={"featureid_left": "fid_left", "featureid_right": "fid_right"}
    )

    # De-duplicate: keep only left < right
    joined = joined[joined["fid_left"] < joined["fid_right"]].copy()
    joined = joined.drop_duplicates(subset=["fid_left", "fid_right"])
    joined = joined.reset_index(drop=True)

    print(f"  Found {len(joined)} adjacent pairs.", flush=True)

    # ── Build adjacency edges ─────────────────────────────────────────────
    edges: list[AdjEdge] = []

    for row in joined.itertuples(index=False):
        fid_a = int(row.fid_left)
        fid_b = int(row.fid_right)

        geom_a = fid_to_geom.get(fid_a)
        geom_b = fid_to_geom.get(fid_b)
        if geom_a is None or geom_b is None:
            continue

        # Shared boundary geometry
        try:
            shared = geom_a.boundary.intersection(geom_b.boundary)
        except TopologicalError:
            continue
        if shared is None or shared.is_empty:
            continue
        # The intersection comes back as one 2-point segment per vertex
        # pair; join them into whole lines so the renderer can smooth them.
        # A border that touches at a point only merges to nothing: keep it,
        # since every edge counts toward the width percentiles.
        merged = shapely.line_merge(shared)
        if not merged.is_empty:
            shared = merged

        # River distance
        idx_a = comid_to_idx.get(fid_a)
        idx_b = comid_to_idx.get(fid_b)
        if idx_a is None or idx_b is None:
            continue
        rdist = river_distance(idx_a, idx_b, net)

        edges.append(AdjEdge(comid_a=fid_a, comid_b=fid_b, geom=shared, river_dist=rdist))

    print(f"  Built {len(edges)} adjacency edges.", flush=True)
    return edges


def recompute_distances(edges: list[AdjEdge], net: dict) -> None:
    """
    Set each edge's river_dist from net, in place.

    The cache stores edges keyed on the source files only, so distances that
    depend on render options (sink attachment) must be refreshed on load.
    """
    from .network import river_distance

    c2i = net["comid_to_idx"]
    for e in edges:
        e.river_dist = river_distance(c2i[e.comid_a], c2i[e.comid_b], net)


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
