"""Line widths, Chaikin smoothing and the adjacency cache key."""

import numpy as np
import pytest

from watershed_mapper.adjacency import cache_key
from watershed_mapper.render import (
    TOP_PCT,
    _auto_params,
    _chaikin_closed,
    _chaikin_open,
    _line_widths,
    _smooth,
)


# ── Line widths ──────────────────────────────────────────────────────────────

def test_widths_run_from_zero_at_threshold_to_max_at_top():
    d = np.array([5.0, 10.0, 100.0, 1000.0, 5000.0, np.inf])
    w = _line_widths(d, threshold=10.0, top=1000.0, max_width=3.0, exponent=1.0)
    assert w[0] == 0.0                       # below threshold: invisible
    assert w[1] == 0.0                       # at threshold: zero width
    assert w[2] == pytest.approx(1.5)        # halfway in log distance
    assert w[3] == pytest.approx(3.0)        # at top
    assert w[4] == pytest.approx(3.0)        # past top: clipped
    assert w[5] == pytest.approx(3.0)        # across watersheds: full width


def test_exponent_thins_the_low_end():
    d = np.array([100.0])
    lin = _line_widths(d, 10.0, 1000.0, 3.0, exponent=1.0)[0]
    steep = _line_widths(d, 10.0, 1000.0, 3.0, exponent=2.0)[0]
    assert steep == pytest.approx(3.0 * 0.5 ** 2)
    assert steep < lin


def test_widths_never_decrease_with_distance():
    d = np.geomspace(1.0, 1e5, 200)
    w = _line_widths(d, 10.0, 1000.0, 3.0, exponent=1.5)
    assert np.all(np.diff(w) >= 0)


def test_auto_params_are_percentiles_of_finite_distances():
    d = np.concatenate([np.arange(1.0, 1001.0), [np.inf, 0.0]])
    threshold, top = _auto_params(d, threshold_pct=60)
    finite = np.arange(1.0, 1001.0)
    assert threshold == pytest.approx(np.percentile(finite, 60))
    assert top == pytest.approx(np.percentile(finite, TOP_PCT))


def test_auto_params_with_no_finite_distances():
    assert _auto_params(np.array([np.inf, 0.0])) == (1.0, 2.0)


# ── Chaikin smoothing ────────────────────────────────────────────────────────

def test_open_line_keeps_its_endpoints():
    pts = np.array([[0.0, 0.0], [1.0, 1.0], [2.0, 0.0], [3.0, 1.0]])
    out = _chaikin_open(pts, 2)
    np.testing.assert_array_equal(out[0], pts[0])
    np.testing.assert_array_equal(out[-1], pts[-1])
    assert len(out) > len(pts)


def test_two_point_line_is_unchanged():
    pts = np.array([[0.0, 0.0], [1.0, 1.0]])
    np.testing.assert_array_equal(_chaikin_open(pts, 3), pts)


def test_closed_ring_stays_closed_and_cuts_corners():
    square = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0], [0.0, 0.0]])
    out = _chaikin_closed(square, 1)
    np.testing.assert_array_equal(out[0], out[-1])
    assert len(out) == 2 * 4 + 1
    assert not any((out == [1.0, 1.0]).all(axis=1))  # the corner is cut


def test_smooth_picks_ring_or_line_and_zero_is_identity():
    square = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0], [0.0, 0.0]])
    np.testing.assert_array_equal(_smooth(square, 0), square)
    np.testing.assert_array_equal(_smooth(square, 1), _chaikin_closed(square, 1))
    open_line = square[:-1]
    np.testing.assert_array_equal(_smooth(open_line, 1), _chaikin_open(open_line, 1))


# ── Cache key ────────────────────────────────────────────────────────────────

def test_cache_key_follows_the_source_files(tmp_path):
    (tmp_path / "flowlines.gpkg").write_bytes(b"flowlines v1")
    (tmp_path / "catchments.gpkg").write_bytes(b"catchments v1")
    k1 = cache_key(str(tmp_path))
    assert cache_key(str(tmp_path)) == k1

    (tmp_path / "catchments.gpkg").write_bytes(b"catchments v2")
    k2 = cache_key(str(tmp_path))
    assert k2 != k1

    (tmp_path / "flowlines.gpkg").unlink()
    assert cache_key(str(tmp_path)) not in (k1, k2)


def test_cache_key_ignores_other_files(tmp_path):
    (tmp_path / "flowlines.gpkg").write_bytes(b"f")
    (tmp_path / "catchments.gpkg").write_bytes(b"c")
    k = cache_key(str(tmp_path))
    (tmp_path / "map.png").write_bytes(b"render")
    assert cache_key(str(tmp_path)) == k
