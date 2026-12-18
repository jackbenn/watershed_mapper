"""River distance on small hand-built networks: the tree, forks and the sea."""

import math

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString, box

from watershed_mapper.network import (
    _lca,
    build_lca_table,
    build_network,
    river_distance,
    river_distances,
)

CRS = "EPSG:5070"


def flowlines(rows):
    """rows: (comid, tocomid, lengthkm, ftype, terminal, coords)."""
    return gpd.GeoDataFrame(
        {
            "comid": [r[0] for r in rows],
            "tocomid": [r[1] for r in rows],
            "lengthkm": [float(r[2]) for r in rows],
            "ftype": [r[3] for r in rows],
            "terminal": [r[4] for r in rows],
        },
        geometry=[LineString(r[5]) for r in rows],
        crs=CRS,
    )


def line(k):
    """A short line well away from every other, for reaches whose place does not matter."""
    return [(10_000 * k, 50_000), (10_000 * k + 500, 50_000)]


def dist(net, a, b):
    c2i = net["comid_to_idx"]
    return river_distance(c2i[a], c2i[b], net)


# ── LCA ──────────────────────────────────────────────────────────────────────

def test_lca_on_a_small_tree():
    #      0
    #     / \
    #    1   2
    #   / \
    #  3   4
    parent = np.array([-1, 0, 0, 1, 1], dtype=np.int32)
    depth = np.array([0, 1, 1, 2, 2], dtype=np.int32)
    anc, LOG = build_lca_table(parent, depth)
    assert _lca(3, 4, anc, depth, LOG) == 1
    assert _lca(3, 2, anc, depth, LOG) == 0
    assert _lca(4, 1, anc, depth, LOG) == 1
    assert _lca(2, 2, anc, depth, LOG) == 2


# ── The tree ─────────────────────────────────────────────────────────────────

@pytest.fixture
def tree_net():
    # 1 and 2 join 3, which flows to the outlet 4; 10 is a separate watershed.
    fl = flowlines([
        (1, 3, 2.0, "StreamRiver", 0, line(1)),
        (2, 3, 5.0, "StreamRiver", 0, line(2)),
        (3, 4, 7.0, "StreamRiver", 0, line(3)),
        (4, 0, 1.0, "StreamRiver", 1, line(4)),
        (10, 0, 3.0, "StreamRiver", 1, line(10)),
    ])
    return build_network(fl, attach_sinks=False)


def test_tributaries_measure_to_their_confluence(tree_net):
    assert dist(tree_net, 1, 2) == pytest.approx(7.0)
    assert dist(tree_net, 1, 3) == pytest.approx(2.0)
    assert dist(tree_net, 1, 4) == pytest.approx(9.0)


def test_distance_is_symmetric_and_zero_to_itself(tree_net):
    assert dist(tree_net, 2, 1) == dist(tree_net, 1, 2)
    assert dist(tree_net, 3, 3) == 0.0


def test_separate_watersheds_are_infinitely_far(tree_net):
    assert math.isinf(dist(tree_net, 1, 10))


def test_vectorized_matches_single(tree_net):
    c2i = tree_net["comid_to_idx"]
    pairs = [(1, 2), (1, 4), (2, 3), (1, 10)]
    a = np.array([c2i[p] for p, _ in pairs])
    b = np.array([c2i[q] for _, q in pairs])
    got = river_distances(a, b, tree_net)
    want = [dist(tree_net, p, q) for p, q in pairs]
    np.testing.assert_array_equal(got, want)


# ── Forks (WSHED-41) ─────────────────────────────────────────────────────────

@pytest.fixture
def fork_net():
    # 20 flows into a fork: the main branch 21 to outlet 23, the minor branch
    # 22 to a different outlet 24. NHDPlus gives 22 no upstream; forks.csv
    # links it to 20.
    fl = flowlines([
        (20, 21, 10.0, "StreamRiver", 0, line(20)),
        (21, 23, 8.0, "StreamRiver", 0, line(21)),
        (22, 24, 6.0, "StreamRiver", 0, line(22)),
        (23, 0, 1.0, "StreamRiver", 1, line(23)),
        (24, 0, 1.0, "StreamRiver", 1, line(24)),
    ])
    forks = pd.DataFrame({"comid": [22], "upcomid": [20]})
    return build_network(fl, attach_sinks=False, forks=forks)


def test_water_above_a_fork_reaches_both_branches(fork_net):
    # 20's water takes the minor branch: its own length, then down 22.
    assert dist(fork_net, 20, 22) == pytest.approx(10.0)
    assert dist(fork_net, 20, 24) == pytest.approx(16.0)
    assert dist(fork_net, 20, 21) == pytest.approx(10.0)


def test_branches_below_a_fork_stay_apart(fork_net):
    # Water never goes back upstream, so the two branches never meet: a
    # canal summit is a divide.
    assert math.isinf(dist(fork_net, 21, 22))


def test_without_forks_the_minor_branch_is_cut_off():
    fl = flowlines([
        (20, 21, 10.0, "StreamRiver", 0, line(20)),
        (21, 0, 8.0, "StreamRiver", 1, line(21)),
        (22, 0, 6.0, "StreamRiver", 1, line(22)),
    ])
    net = build_network(fl, attach_sinks=False)
    assert math.isinf(dist(net, 20, 22))


# ── The sea (WSHED-30, WSHED-47) ─────────────────────────────────────────────

# A small Hell Gate. A shoreline chain C1 → C2 → C3 runs a long way round
# (C1 and C2 are 100 km each). A tidal strait H forks: its main branch M
# joins the chain at C1, its minor branch N joins at C3. Stream X drains into
# N and stream Y into C1. The strait's reaches lie in a river area polygon
# touching the sea polygon.
L = dict(C1=100.0, C2=100.0, C3=1.0, H=2.0, M=3.0, N=4.0, X=5.0, Y=6.0)
ID = dict(C1=1, C2=2, C3=3, H=4, M=5, N=6, X=7, Y=8)


def sea_flowlines():
    def strait(x0):
        return [(x0, 500), (x0 + 200, 500)]

    rows = [
        ("C1", "C2", "Coastline", 0, line(31)),
        ("C2", "C3", "Coastline", 0, line(32)),
        ("C3", None, "Coastline", 1, line(33)),
        ("H", "M", "ArtificialPath", 0, strait(100)),
        ("M", "C1", "ArtificialPath", 0, strait(400)),
        ("N", "C3", "ArtificialPath", 0, strait(700)),
        ("X", "N", "StreamRiver", 0, line(37)),
        ("Y", "C1", "StreamRiver", 0, line(38)),
    ]
    return flowlines([
        (ID[k], ID[to] if to else 0, L[k], ft, term, xy)
        for k, to, ft, term, xy in rows
    ])


def sea_water():
    return gpd.GeoDataFrame(
        {"ftype": ["StreamRiver", "SeaOcean"]},
        geometry=[box(0, 0, 1000, 1000), box(1000, 0, 2000, 1000)],
        crs=CRS,
    )


SEA_FORKS = pd.DataFrame({"comid": [ID["N"]], "upcomid": [ID["H"]]})


def test_without_the_sea_the_route_goes_the_long_way_round():
    net = build_network(sea_flowlines(), attach_sinks=False, forks=SEA_FORKS)
    # Down the tree to C3: X, N against Y, C1, C2.
    long_way = L["X"] + L["N"] + L["Y"] + L["C1"] + L["C2"]
    assert dist(net, ID["X"], ID["Y"]) == pytest.approx(long_way)


def test_the_sea_is_two_way_through_the_strait():
    net = build_network(
        sea_flowlines(), attach_sinks=False, forks=SEA_FORKS, water=sea_water(),
    )
    c = net["sea"]["counts"]
    assert c["coast"] == 3 and c["tidal"] == 3
    # X down to N, back up through the fork to H, down H and M to C1, then
    # Y's own length: never upstream on land, both ways at sea.
    short_way = L["X"] + L["H"] + L["H"] + L["M"] + L["Y"]
    assert dist(net, ID["X"], ID["Y"]) == pytest.approx(short_way)


def test_areas_away_from_the_sea_are_not_sea():
    water = gpd.GeoDataFrame(
        {"ftype": ["StreamRiver", "SeaOcean"]},
        geometry=[box(0, 0, 1000, 1000), box(5000, 0, 6000, 1000)],
        crs=CRS,
    )
    net = build_network(sea_flowlines(), attach_sinks=False, forks=SEA_FORKS, water=water)
    assert net["sea"]["counts"]["tidal"] == 0
    long_way = L["X"] + L["N"] + L["Y"] + L["C1"] + L["C2"]
    assert dist(net, ID["X"], ID["Y"]) == pytest.approx(long_way)
