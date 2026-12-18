"""Catchment snapping and simplification for the bulk NHDPlus files (WSHED-48)."""

import geopandas as gpd
import shapely
from shapely.geometry import Polygon

from watershed_mapper.nhdplus_bulk import simplify_catchments


def staircase(x0, x1, y0, y1, step=30.0):
    """A rectangle whose top edge is a 30 m stair-step, like a grid-traced catchment."""
    top = []
    x, y = x1, y1
    up = True
    while x > x0:
        top.append((x, y))
        x -= step
        top.append((x, y))
        y = y + step if up else y - step
        up = not up
    top.append((x0, y))
    return Polygon([(x0, y0), (x1, y0)] + top)


def test_seam_between_vpus_still_touches_after_simplifying():
    # Two catchments from different VPUs share the line x = 0, but the
    # right one has an extra vertex on it and both are off by a hair, as
    # where two NHDPlus processing units meet.
    left = Polygon([(-3000, 0), (0, 0), (0, 3000), (-3000, 3000)])
    right = Polygon([(1e-9, 0), (3000, 0), (3000, 3000), (-1e-9, 3000), (0, 1500)])
    gdf = gpd.GeoDataFrame(
        {"featureid": [1, 2], "vpu": ["02", "04"]},
        geometry=[left, right], crs="EPSG:5070",
    )
    out = simplify_catchments(gdf)
    a, b = out.geometry.iloc[0], out.geometry.iloc[1]
    assert shapely.touches(a, b)
    assert shapely.intersection(a.boundary, b.boundary).length > 2900


def test_stair_steps_are_simplified_and_shared_borders_kept():
    lower = staircase(0, 3000, 0, 1500)
    upper = shapely.difference(Polygon([(0, 0), (3000, 0), (3000, 4000), (0, 4000)]), lower)
    gdf = gpd.GeoDataFrame(
        {"featureid": [1, 2], "vpu": ["17", "17"]},
        geometry=[lower, upper], crs="EPSG:5070",
    )
    out = simplify_catchments(gdf)
    a, b = out.geometry.iloc[0], out.geometry.iloc[1]
    assert shapely.get_num_coordinates(a) < shapely.get_num_coordinates(lower) / 4
    assert shapely.touches(a, b)
    assert shapely.coverage_is_valid(out.geometry.values)
    assert "vpu" not in out.columns
