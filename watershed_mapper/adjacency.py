"""
Find spatially adjacent catchment pairs, extract their shared boundary geometry,
and compute river distances between them.

Steps
-----
1. Spatial index join (R-tree backed) to find catchment polygon pairs that share
   any boundary (predicate='touches').
2. Filter self-joins and duplicates (keep pair where left_index < right_index).
3. Extract shared boundary geometry via polygon boundary intersection.
4. Waterbody masking: pairs whose shared boundary is adjacent to a large
   waterbody (area > lake_threshold_km2) get river_distance = inf, so they
   render as strong boundary lines (Phase 1 treatment).
5. Compute river_distance for remaining pairs.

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
    river_dist: float     # km, or inf for cross-watershed / large-lake pairs


# ── Main function ─────────────────────────────────────────────────────────────

def build_adjacency(
    catchments: "gpd.GeoDataFrame",
    waterbodies: "gpd.GeoDataFrame",
    comid_to_idx: dict[int, int],
    net: dict,
    lake_threshold_km2: float = 10.0,
) -> list[AdjEdge]:
    """
    Build the list of adjacent catchment pairs with shared boundary geometry
    and river distances.

    Parameters
    ----------
    catchments        : GeoDataFrame with featureid (int) and geometry columns
    waterbodies       : GeoDataFrame with ftype, fcode, areasqkm, geometry
    comid_to_idx      : comid → network index mapping (from build_network)
    net               : network dict (from build_network)
    lake_threshold_km2: waterbody area above which cross-boundary pairs get inf

    Returns
    -------
    list of AdjEdge
    """
    import geopandas as gpd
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

    # ── Waterbody spatial index for fast intersection tests ───────────────
    from shapely.strtree import STRtree
    wb_geoms_list = (
        list(waterbodies["geometry"])
        if waterbodies is not None and len(waterbodies) > 0
        else []
    )
    wb_tree = STRtree(wb_geoms_list) if wb_geoms_list else None

    # ── Build adjacency edges ─────────────────────────────────────────────
    edges: list[AdjEdge] = []
    skipped_water = 0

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

        # Skip pairs whose shared boundary crosses ANY waterbody —
        # these are opposite-bank catchments bisected by a stream/lake.
        # The waterbody fill in the render will cover those gaps cleanly.
        if wb_tree is not None and _intersects_any(shared, wb_tree, wb_geoms_list):
            skipped_water += 1
            continue

        # River distance
        idx_a = comid_to_idx.get(fid_a)
        idx_b = comid_to_idx.get(fid_b)
        if idx_a is None or idx_b is None:
            continue
        rdist = river_distance(idx_a, idx_b, net)

        edges.append(AdjEdge(comid_a=fid_a, comid_b=fid_b, geom=shared, river_dist=rdist))

    print(
        f"  Built {len(edges)} adjacency edges "
        f"({skipped_water} skipped — cross-water boundaries).",
        flush=True,
    )
    return edges


# ── Waterbody helpers ─────────────────────────────────────────────────────────

def _intersects_any(shared_geom, tree: "STRtree", geom_list: list) -> bool:
    """Return True if shared_geom intersects any geometry in geom_list (STRtree accelerated)."""
    candidates = tree.query(shared_geom)
    for idx in candidates:
        try:
            if geom_list[idx].intersects(shared_geom):
                return True
        except Exception:
            pass
    return False


def _large_lake_geoms(
    waterbodies: "gpd.GeoDataFrame",
    threshold_km2: float,
) -> Optional["gpd.GeoSeries"]:
    """Return geometries of large lakes (area > threshold_km2), or None."""
    if waterbodies is None or len(waterbodies) == 0:
        return None

    if "areasqkm" not in waterbodies.columns:
        return None

    large = waterbodies[waterbodies["areasqkm"] > threshold_km2]
    if len(large) == 0:
        return None

    return large["geometry"]


# ── Convenience: distance array for rendering ─────────────────────────────────

def distances_array(edges: list[AdjEdge]) -> np.ndarray:
    """Return a 1-D float array of river distances from the edge list."""
    return np.array([e.river_dist for e in edges], dtype=np.float64)


# ── Edge-list cache ───────────────────────────────────────────────────────────

# Bump when AdjEdge or build_adjacency changes in a way that alters its output,
# so caches written by older code are rebuilt rather than reused.
CACHE_VERSION = 1
CACHE_FILENAME = "adjacency.pkl"
_SOURCE_FILES = ("flowlines.gpkg", "catchments.gpkg", "waterbodies.gpkg")


def cache_key(data_dir: str, lake_threshold_km2: float) -> str:
    """Hash of the source GeoPackages' contents plus build parameters."""
    import hashlib
    import os

    h = hashlib.sha256()
    h.update(f"v{CACHE_VERSION} lake={lake_threshold_km2!r}".encode())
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
