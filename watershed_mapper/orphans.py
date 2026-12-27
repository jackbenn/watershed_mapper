"""
Attach catchments that have no flowline to the reach tree (WSHED-40).

NHDPlus has catchments with no flowline in them (a negative featureid):
land that drains nowhere on the surface, such as closed depressions, lava
plains and playas. Call them orphans. Left out of the tree, none of their
borders could be measured, and heavy borders between network catchments
stopped dead where they met one.

Fill and spill
--------------
Each orphan is treated as a depression that, if it filled, would overflow
into its lowest neighbour. Orphans are attached by priority-flood over the
catchment adjacency graph (Barnes, Lehman & Mulla 2014):

- A queue holds candidate attachments (orphan, attached neighbour), keyed
  by the neighbour's level, lowest first. A network catchment's level is its
  reach's smoothed minimum elevation; the queue starts with every border
  between a network catchment and an orphan.
- The lowest candidate whose orphan is still unattached wins: the orphan
  attaches to that neighbour and takes its level (the level at which it
  spills), and its borders with unattached orphans join the queue.
- Ties go to the longest shared border. Neighbours that meet only at a
  corner are not ways out. Without elevations (a data
  directory fetched before them) every level is equal, so orphans attach by
  longest shared border alone.

An orphan surrounded only by orphans is attached once one of them is, and
then spills at that level. A group of orphans that touches no network
catchment (an island with no streams, a group cut off by the box edge) is
rooted at its largest member and grown the same way, so it is one closed
basin: its outline is drawn at full weight and its inner borders by
distance within it.

Each orphan becomes a reach without geometry, a child of its neighbour's
reach in the tree, with the straight-line length from its centroid to that
reach (to the neighbour's centroid if the neighbour is another orphan or a
catchment whose reach lies outside the box), as interior sinks are charged
(WSHED-29). The distance code needs no special case.
"""

from __future__ import annotations

import heapq
import sys
from typing import Optional

import numpy as np


def find_orphan_attachments(
    catchments: "gpd.GeoDataFrame",
    edges: list,
    flowlines: "gpd.GeoDataFrame",
    reaches: set[int],
    elevation: "Optional[pd.Series]" = None,
) -> tuple["pd.DataFrame", dict]:
    """
    Choose where each orphan catchment spills to (see the module docstring).

    Parameters
    ----------
    catchments : GeoDataFrame with featureid and geometry
    edges      : AdjEdge list over all catchments (from build_adjacency)
    flowlines  : the flowlines, for the gap to a neighbour's reach
    reaches    : comids of every reach in the tree (flowlines and those
                 traced beyond the box); a catchment not among them is an
                 orphan
    elevation  : minimum elevation (m) by comid, or None

    Returns
    -------
    (rows, stats). rows has one row per orphan: comid (its featureid),
    tocomid (the reach or orphan it spills into, 0 for the root of a closed
    group) and lengthkm, in the form build_network takes. stats has keys
    orphans, by_elevation (attached where elevations decided it), by_border
    (attached by shared border alone), groups (closed groups left) and
    area_km2 (of all orphans).
    """
    import pandas as pd
    import shapely

    fids = catchments["featureid"].to_numpy(dtype=np.int64)
    is_orphan = ~np.isin(fids, np.fromiter(reaches, dtype=np.int64, count=len(reaches)))
    stats = {"orphans": int(is_orphan.sum()), "by_elevation": 0, "by_border": 0,
             "groups": 0, "area_km2": 0.0}
    empty = pd.DataFrame({"comid": [], "tocomid": [], "lengthkm": []}).astype(
        {"comid": "int64", "tocomid": "int64", "lengthkm": "float64"})
    if not is_orphan.any():
        return empty, stats

    pos = {int(f): k for k, f in enumerate(fids)}
    n = len(fids)

    # ── Borders that touch an orphan, with their lengths in metres ────────
    a = np.fromiter((pos.get(e.comid_a, -1) for e in edges), dtype=np.int64, count=len(edges))
    b = np.fromiter((pos.get(e.comid_b, -1) for e in edges), dtype=np.int64, count=len(edges))
    ok = (a >= 0) & (b >= 0)
    ok[ok] &= is_orphan[a[ok]] | is_orphan[b[ok]]
    rows = np.flatnonzero(ok)
    a, b = a[rows], b[rows]
    border = _lengths_m([edges[i].geom for i in rows], catchments.crs)
    # Water cannot spill through a corner: neighbours that meet at a point
    # only are not ways out.
    line = border > 0
    a, b, border = a[line], b[line], border[line]

    nbrs: list[list[tuple[int, float]]] = [[] for _ in range(n)]
    for x, y, w in zip(a.tolist(), b.tolist(), border.tolist()):
        nbrs[x].append((y, w))
        nbrs[y].append((x, w))

    # ── Levels ────────────────────────────────────────────────────────────
    level = np.zeros(n)
    have_elev = elevation is not None and len(elevation) > 0
    if have_elev:
        level = pd.Series(fids).map(elevation).to_numpy(dtype=np.float64, copy=True)
        # A network catchment with no elevation (its reach lies in a VPU
        # that was not downloaded) is a last resort.
        level[np.isnan(level) & ~is_orphan] = np.inf

    # ── Priority-flood ────────────────────────────────────────────────────
    parent = np.full(n, -1, dtype=np.int64)
    attached = ~is_orphan.copy()
    spill = np.full(n, np.nan)
    decided_by_level = np.zeros(n, dtype=bool)
    heap: list[tuple[float, float, int, int]] = []
    for x in np.flatnonzero(~is_orphan):
        for y, w in nbrs[x]:
            if is_orphan[y]:
                heap.append((float(level[x]), -w, y, int(x)))
    heapq.heapify(heap)
    # Which orphans had network neighbours at different levels: there the
    # elevations made the choice.
    levels_seen: dict[int, set] = {}
    for lv, _, y, _ in heap:
        levels_seen.setdefault(y, set()).add(lv)

    def _flood() -> None:
        while heap:
            lv, _, y, x = heapq.heappop(heap)
            if attached[y]:
                continue
            attached[y] = True
            parent[y] = x
            spill[y] = lv
            decided_by_level[y] = len(levels_seen.get(y, ())) > 1
            for z, w in nbrs[y]:
                if not attached[z]:
                    heapq.heappush(heap, (lv, -w, z, y))
                    levels_seen.setdefault(z, set()).add(lv)

    _flood()

    # ── Closed groups: root each at its largest member ────────────────────
    left = np.flatnonzero(is_orphan & ~attached)
    roots: list[int] = []
    if len(left):
        area = catchments.geometry.iloc[left].to_crs("EPSG:6933").area.to_numpy()
        for k in left[np.argsort(-area, kind="stable")]:
            if attached[k]:
                continue
            attached[k] = True
            roots.append(int(k))
            levels_seen.clear()
            for z, w in nbrs[k]:
                if not attached[z]:
                    heap.append((0.0, -w, z, int(k)))
            heapq.heapify(heap)
            _flood()

    # ── Gap lengths ───────────────────────────────────────────────────────
    orphans = np.flatnonzero(is_orphan)
    cat_5070 = catchments.geometry.to_crs("EPSG:5070").to_numpy()
    centroid = shapely.centroid(cat_5070)
    reach_geom = dict(zip(flowlines["comid"].astype(np.int64).tolist(),
                          flowlines.geometry.to_crs("EPSG:5070").to_numpy()))
    tocomid = np.zeros(len(orphans), dtype=np.int64)
    gap = np.zeros(len(orphans))
    for k, o in enumerate(orphans.tolist()):
        p = int(parent[o])
        if p < 0:
            continue
        tocomid[k] = fids[p]
        target = centroid[p] if is_orphan[p] else reach_geom.get(int(fids[p]), centroid[p])
        gap[k] = shapely.distance(centroid[o], target) / 1000.0

    stats["groups"] = len(roots)
    attached_by_net = parent[orphans] >= 0
    stats["by_elevation"] = int((decided_by_level[orphans] & attached_by_net).sum()) if have_elev else 0
    stats["by_border"] = int(attached_by_net.sum()) - stats["by_elevation"]
    stats["area_km2"] = float(catchments.geometry.iloc[orphans].to_crs("EPSG:6933").area.sum() / 1e6)
    stats["elevation"] = bool(have_elev)
    out = pd.DataFrame({"comid": fids[orphans], "tocomid": tocomid, "lengthkm": gap})
    return out, stats


def _lengths_m(geoms: list, crs) -> np.ndarray:
    """Lengths (m) of geometries in crs, measured in Albers."""
    import geopandas as gpd

    if not geoms:
        return np.zeros(0)
    return gpd.GeoSeries(geoms, crs=crs).to_crs("EPSG:5070").length.to_numpy()


def print_orphan_stats(stats: Optional[dict]) -> None:
    """One line on what the attachment did, to stderr."""
    if not stats or not stats["orphans"]:
        return
    if stats.get("elevation"):
        how = (f"{stats['by_elevation']} spilling to their lowest neighbour, "
               f"{stats['by_border']} with one way out or tied")
    else:
        how = (f"{stats['by_border']} by longest shared border (no elevation.csv: "
               "run `watershed-mapper fetch` on this directory again to add it)")
    print(
        f"Orphans: {stats['orphans']} catchments with no flowline "
        f"({stats['area_km2']:,.0f} km²): {how}; {stats['groups']} closed "
        f"group{'s' if stats['groups'] != 1 else ''} left on their own",
        file=sys.stderr,
    )
