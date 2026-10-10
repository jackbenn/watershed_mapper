"""
Diagnostic output for --verbose: per-phase timing and data bounds.

All output goes to stderr, alongside the CLI's progress messages.
"""

from __future__ import annotations

import sys
import time
from contextlib import contextmanager


@contextmanager
def phase(name: str, enabled: bool, indent: int = 0):
    """Time the enclosed block and print its duration when enabled."""
    start = time.perf_counter()
    try:
        yield
    finally:
        if enabled:
            elapsed = time.perf_counter() - start
            pad = "  " * indent
            print(f"{pad}[time] {name}: {elapsed:.2f}s", file=sys.stderr, flush=True)


def lonlat_bounds(gdf: "gpd.GeoDataFrame") -> tuple[float, float, float, float]:
    """Return (lon_min, lat_min, lon_max, lat_max) of a GeoDataFrame in WGS-84."""
    import pyproj

    minx, miny, maxx, maxy = gdf.total_bounds
    crs = gdf.crs or "EPSG:4326"
    if pyproj.CRS(crs).equals(pyproj.CRS("EPSG:4326")):
        return float(minx), float(miny), float(maxx), float(maxy)
    tr = pyproj.Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    return tuple(float(v) for v in tr.transform_bounds(minx, miny, maxx, maxy))


def print_bounds(label: str, bounds: tuple[float, float, float, float]) -> None:
    """Print bounds in the form `--bbox` accepts, ready to copy and tweak."""
    vals = " ".join(f"{v:.4f}" for v in bounds)
    print(f"[bounds] {label}: --bbox {vals}", file=sys.stderr, flush=True)


class Laps:
    """Split timer: each call prints time since the previous call when enabled."""

    def __init__(self, enabled: bool, indent: int = 1):
        self.enabled = enabled
        self.indent = indent
        self.last = time.perf_counter()

    def __call__(self, name: str) -> None:
        now = time.perf_counter()
        if self.enabled:
            pad = "  " * self.indent
            print(f"{pad}[time] {name}: {now - self.last:.2f}s", file=sys.stderr, flush=True)
        self.last = now
