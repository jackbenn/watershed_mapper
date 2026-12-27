"""Attaching catchments with no flowline (WSHED-40): fill and spill."""

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString, box

from watershed_mapper.adjacency import build_adjacency, recompute_distances
from watershed_mapper.network import build_network
from watershed_mapper.orphans import find_orphan_attachments

X0, Y0, S = -100.0, 40.0, 0.01   # 0.01° squares, about 0.85 × 1.1 km


def cell(i, j, w=1, h=1):
    return box(X0 + i * S, Y0 + j * S, X0 + (i + w) * S, Y0 + (j + h) * S)


def setup(cells, reaches, elev=None):
    """
    cells: {featureid: polygon}; reaches: {comid: tocomid} for the network
    catchments, each given a short flowline inside its cell.
    """
    cat = gpd.GeoDataFrame(
        {"featureid": list(cells)}, geometry=list(cells.values()), crs="EPSG:4326")
    lines = []
    for c in reaches:
        p = cells[c].centroid
        lines.append(LineString([(p.x, p.y + S / 4), (p.x, p.y - S / 4)]))
    fl = gpd.GeoDataFrame(
        {"comid": list(reaches), "tocomid": list(reaches.values()),
         "lengthkm": [0.5] * len(reaches)},
        geometry=lines, crs="EPSG:4326")
    edges = build_adjacency(cat, workers=1)
    e = None if elev is None else pd.Series(elev)
    rows, stats = find_orphan_attachments(cat, edges, fl, set(reaches), e)
    return cat, fl, edges, rows.set_index("comid"), stats


def test_spills_to_lower_neighbour():
    # A | O | B in a row; both reaches drain to an outlet R below A, the
    # lowest of all, which meets O only at a corner.
    cells = {1: cell(0, 0), -1: cell(1, 0), 2: cell(2, 0), 9: cell(0, -1)}
    reaches = {1: 9, 2: 9, 9: 0}
    _, _, _, rows, stats = setup(cells, reaches, {1: 100.0, 2: 500.0, 9: 50.0})
    assert rows.loc[-1, "tocomid"] == 1
    _, _, _, rows, _ = setup(cells, reaches, {1: 900.0, 2: 500.0, 9: 950.0})
    assert rows.loc[-1, "tocomid"] == 2
    assert stats["orphans"] == 1 and stats["groups"] == 0


def test_orphan_surrounded_by_orphans_spills_through_them():
    # A | O1 | O2 | B: O2 touches the high reach B and the orphan O1, which
    # spills to the low reach A, so O2 spills through O1.
    cells = {1: cell(0, 0), -1: cell(1, 0), -2: cell(2, 0), 2: cell(3, 0)}
    reaches = {1: 0, 2: 0}
    _, _, _, rows, stats = setup(cells, reaches, {1: 100.0, 2: 500.0})
    assert rows.loc[-1, "tocomid"] == 1
    assert rows.loc[-2, "tocomid"] == -1
    # A centre-to-centre gap, about one cell across.
    assert 0.7 < rows.loc[-2, "lengthkm"] < 1.0
    assert stats["groups"] == 0


def test_tie_goes_to_longest_border():
    # O touches A along a whole side and B along half of one; no elevations.
    cells = {1: cell(0, 0), -1: cell(1, 0), 2: box(X0 + 1.5 * S, Y0 + S, X0 + 2 * S, Y0 + 2 * S)}
    reaches = {1: 0, 2: 0}
    _, _, _, rows, stats = setup(cells, reaches)
    assert rows.loc[-1, "tocomid"] == 1
    assert stats["by_elevation"] == 0


def test_closed_group_rooted_at_largest():
    cells = {1: cell(0, 0), -1: cell(5, 0, 2), -2: cell(7, 0)}
    _, _, _, rows, stats = setup(cells, {1: 0}, {1: 100.0})
    assert rows.loc[-1, "tocomid"] == 0
    assert rows.loc[-2, "tocomid"] == -1
    assert stats["groups"] == 1


def test_distances_through_attached_orphan():
    # A | O | B: O spills to A, so A–O is short and O–B is A–B plus the gap.
    cells = {1: cell(0, 0), -1: cell(1, 0), 2: cell(2, 0), 9: cell(0, -1)}
    reaches = {1: 9, 2: 9, 9: 0}
    cat, fl, edges, rows, _ = setup(cells, reaches, {1: 100.0, 2: 500.0, 9: 50.0})
    net = build_network(fl, attach_sinks=False, orphans=rows.reset_index())
    assert net["n_orphans"] == 1
    recompute_distances(edges, net)
    d = {(e.comid_a, e.comid_b): e.river_dist for e in edges}
    gap = rows.loc[-1, "lengthkm"]
    assert d[(-1, 1)] == pytest.approx(gap)
    assert d[(-1, 2)] == pytest.approx(gap + 0.5 + 0.5)
    assert np.isfinite(list(d.values())).all()
