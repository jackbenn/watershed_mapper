"""
NHDPlusV2 from EPA's bulk downloads, for `fetch` (WSHED-48).

USGS retired the WFS that pynhd's WaterData used, and its replacement takes
20–120 s per request, so a state-sized region would take hours. EPA still
publishes NHDPlusV2.1 as 7z archives, one set per vector processing unit
(VPU, e.g. 02 Mid-Atlantic). This module downloads the archives a region
touches once, keeps only the shapefiles `fetch` reads, and clips them
locally:

    NHDSnapshot       → NHDFlowline, NHDWaterbody, NHDArea
    NHDPlusCatchment  → Catchment
    NHDPlusAttributes → elevslope (a table: reach elevations, WSHED-40)

VPU outlines come from the GlobalData archive's BoundaryUnit layer. File
names carry version numbers that differ between VPUs, so they are found by
listing the bucket. Everything is cached under cache/nhdplus/ (relative to
the working directory, beside pynhd's VAA cache): about 0.2–0.5 GB per VPU.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
import warnings
import xml.etree.ElementTree as ET

BUCKET = "https://dmap-data-commons-ow.s3.amazonaws.com"
DATA_PREFIX = "NHDPlusV21/Data/"
GLOBAL_KEY = DATA_PREFIX + "GlobalData/NHDPlusV21_NHDPlusGlobalData_03.7z"
CACHE_DIR = os.path.join("cache", "nhdplus")

# Shapefiles kept from each archive, by the layer name `read` takes.
LAYERS = {
    "flowlines":   ("NHDSnapshot", "NHDFlowline"),
    "waterbodies": ("NHDSnapshot", "NHDWaterbody"),
    "areas":       ("NHDSnapshot", "NHDArea"),
    "catchments":  ("NHDPlusCatchment", "Catchment"),
}
# Tables kept from each archive (dBASE files with no geometry).
TABLES = {
    "elevation": ("NHDPlusAttributes", "elevslope"),
}
_SHP_PARTS = (".shp", ".shx", ".dbf", ".prj", ".cpg")
_DONE = ".complete"


# ── Downloads ────────────────────────────────────────────────────────────────

def _download(url: str, dest: str) -> None:
    """Download url to dest, via a temporary file, printing progress."""
    tmp = dest + ".part"
    with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        step = 50 * 2 ** 20
        mark = step
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if done >= mark:
                print(f"    {done / 1e6:.0f} / {total / 1e6:.0f} MB", file=sys.stderr, flush=True)
                mark += step
    os.replace(tmp, dest)


def _list_keys(prefix: str) -> list[str]:
    """Every object key in the bucket under prefix."""
    ns = "{http://s3.amazonaws.com/doc/2006-03-01/}"
    keys: list[str] = []
    token = None
    while True:
        url = f"{BUCKET}/?list-type=2&prefix={prefix}"
        if token:
            url += "&continuation-token=" + urllib.parse.quote(token)
        with urllib.request.urlopen(url, timeout=60) as r:
            root = ET.fromstring(r.read())
        keys += [e.text for e in root.iter(ns + "Key")]
        if root.findtext(ns + "IsTruncated") != "true":
            return keys
        token = root.findtext(ns + "NextContinuationToken")


def _extract(archive: str, basenames: list[str], dest: str, table: bool = False) -> None:
    """
    Extract the shapefiles named (without extension) from a 7z, flat into
    dest; with table, the dBASE tables of those names.
    """
    import py7zr

    parts, main = ((".dbf", ".cpg"), ".dbf") if table else (_SHP_PARTS, ".shp")
    wanted = {b.lower() + ext for b in basenames for ext in parts}
    with py7zr.SevenZipFile(archive) as z:
        targets = [n for n in z.getnames() if os.path.basename(n).lower() in wanted]
        missing = {b for b in basenames
                   if not any(os.path.basename(n).lower() == b.lower() + main for n in targets)}
        if missing:
            raise RuntimeError(f"{os.path.basename(archive)} has no {', '.join(sorted(missing))}{main}")
        tmpdir = dest + ".extract"
        shutil.rmtree(tmpdir, ignore_errors=True)
        z.extract(path=tmpdir, targets=targets)
    os.makedirs(dest, exist_ok=True)
    for n in targets:
        os.replace(os.path.join(tmpdir, n), os.path.join(dest, os.path.basename(n)))
    shutil.rmtree(tmpdir, ignore_errors=True)


def _boundaries():
    """The VPU outlines (GeoDataFrame with drainage, vpu, name), downloading GlobalData once."""
    import geopandas as gpd

    dest = os.path.join(CACHE_DIR, "global")
    shp = os.path.join(dest, "BoundaryUnit.shp")
    if not os.path.exists(shp):
        os.makedirs(CACHE_DIR, exist_ok=True)
        archive = os.path.join(CACHE_DIR, "GlobalData.7z")
        print("Downloading NHDPlusV2 VPU boundaries (87 MB, once) …", file=sys.stderr)
        _download(f"{BUCKET}/{GLOBAL_KEY}", archive)
        _extract(archive, ["BoundaryUnit"], dest)
        os.remove(archive)
    b = gpd.read_file(shp)
    b = b[b["UnitType"] == "VPU"]
    return b.rename(columns={"DrainageID": "drainage", "UnitID": "vpu", "UnitName": "name"})[
        ["drainage", "vpu", "name", "geometry"]
    ]


def vpus_for(geom) -> list[tuple[str, str, str]]:
    """(drainage, vpu, name) of every VPU a WGS-84 geometry touches."""
    import geopandas as gpd

    b = _boundaries()
    g = gpd.GeoSeries([geom], crs="EPSG:4326").to_crs(b.crs).iloc[0]
    hit = b[b.intersects(g)].sort_values("vpu")
    return list(zip(hit["drainage"], hit["vpu"], hit["name"]))


def _ensure(drainage: str, vpu: str, archive_kind: str) -> str:
    """Directory holding one VPU's shapefiles from one archive, downloading it if needed."""
    dest = os.path.join(CACHE_DIR, vpu, archive_kind)
    if os.path.exists(os.path.join(dest, _DONE)):
        return dest
    pat = re.compile(rf"NHDPlusV21_{drainage}_{vpu}_{archive_kind}_\d+\.7z$")
    keys = [k for k in _list_keys(f"{DATA_PREFIX}NHDPlus{drainage}/") if pat.search(k)]
    if not keys:
        raise RuntimeError(f"No {archive_kind} archive for VPU {vpu} in the EPA bucket")
    key = sorted(keys)[-1]
    archive = os.path.join(CACHE_DIR, os.path.basename(key))
    print(f"  Downloading VPU {vpu} {archive_kind} ({os.path.basename(key)}) …", file=sys.stderr)
    _download(f"{BUCKET}/{key}", archive)
    print(f"  Extracting …", file=sys.stderr, flush=True)
    names = [shp for kind, shp in LAYERS.values() if kind == archive_kind]
    tables = [t for kind, t in TABLES.values() if kind == archive_kind]
    if names:
        _extract(archive, names, dest)
    if tables:
        _extract(archive, tables, dest, table=True)
    os.remove(archive)
    open(os.path.join(dest, _DONE), "w").close()
    return dest


# ── Reading ──────────────────────────────────────────────────────────────────

def read(layer: str, geom, vpus: list[tuple[str, str, str]]) -> "gpd.GeoDataFrame":
    """
    One layer ('flowlines', 'waterbodies', 'areas' or 'catchments') for the
    features intersecting a WGS-84 geometry, from the given VPUs: in
    EPSG:4326, 2-D, with lower-case column names.
    """
    import geopandas as gpd
    import pandas as pd
    import shapely

    archive_kind, shp = LAYERS[layer]
    parts = []
    for drainage, vpu, _ in vpus:
        path = os.path.join(_ensure(drainage, vpu, archive_kind), shp + ".shp")
        with warnings.catch_warnings():
            # NHDFlowline is "Measured 3D"; pyogrio drops M with a warning.
            warnings.filterwarnings("ignore", message="Measured")
            crs = gpd.read_file(path, rows=0).crs
            g = gpd.GeoSeries([geom], crs="EPSG:4326").to_crs(crs).iloc[0]
            gdf = gpd.read_file(path, bbox=tuple(g.bounds))
        gdf = gdf[gdf.intersects(g)]
        if len(gdf):
            # Column case differs between VPUs (FTYPE, FType): lower-case
            # each part before they are joined.
            gdf.columns = [c if c == "geometry" else c.lower() for c in gdf.columns]
            parts.append(gdf.to_crs("EPSG:4326").assign(vpu=vpu))
    if not parts:
        return gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
    gdf = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs="EPSG:4326")
    gdf.columns = [c if c == "geometry" else c.lower() for c in gdf.columns]
    gdf = gdf.set_geometry("geometry")
    gdf["geometry"] = shapely.force_2d(gdf.geometry.values)
    key = "featureid" if layer == "catchments" else "comid"
    if key in gdf.columns:
        gdf = gdf.drop_duplicates(key).reset_index(drop=True)
    return gdf


def elevations(comids: set[int], vpus: list[tuple[str, str, str]]) -> "pd.Series":
    """
    Smoothed minimum elevation (m) of each reach among comids that the
    given VPUs describe, indexed by comid: MINELEVSMO from elevslope, which
    NHDPlus gives in centimetres.
    """
    import pandas as pd
    import pyogrio

    archive_kind, table = TABLES["elevation"]
    parts = []
    for drainage, vpu, _ in vpus:
        path = os.path.join(_ensure(drainage, vpu, archive_kind), table + ".dbf")
        d = pyogrio.read_dataframe(path, read_geometry=False)
        d.columns = [c.lower() for c in d.columns]
        d = d[d["comid"].isin(comids)]
        parts.append(pd.Series(d["minelevsmo"].to_numpy(dtype=float) / 100.0,
                               index=d["comid"].astype("int64").to_numpy()))
    if not parts:
        return pd.Series(dtype=float)
    s = pd.concat(parts)
    s = s[s > -9000]          # -9998 marks a missing value
    return s[~s.index.duplicated()].rename("minelev_m").rename_axis("comid")


# ── Catchment outlines ───────────────────────────────────────────────────────

SNAP_M = 1.0
SIMPLIFY_M = 40.0


def simplify_catchments(gdf: "gpd.GeoDataFrame") -> "gpd.GeoDataFrame":
    """
    Snap and simplify catchment outlines as one coverage.

    The bulk catchments are traced from the 30 m elevation grid, so their
    borders are stair-steps, and neighbours' shared edges differ in the last
    digits (slivers of ~1e-16 square degrees), which the renderer's polygon
    union rejects. Snapping to a 1 m grid in Albers makes shared edges
    identical; coverage simplification at 40 m then removes the stair-steps
    while every border stays shared exactly. 40 m was Jack's choice
    (2026-12-18), closest to the old service's simplified outlines.

    Each VPU was made separately, so where two meet the shared border runs
    along the same line with different vertices and last digits. Catchments
    on a seam are first snapped to their neighbours across it (within 1 m,
    which inserts the neighbour's vertices), so both sides share one vertex
    set and the region is one valid coverage. Needs the `vpu` column `read`
    adds.
    """
    import geopandas as gpd
    import numpy as np
    import shapely

    if len(gdf) == 0:
        return gdf.drop(columns="vpu", errors="ignore")
    g = gdf.geometry.to_crs("EPSG:5070").values
    g = _snap_seams(g, gdf["vpu"].to_numpy())
    g = shapely.set_precision(g, SNAP_M)
    if not shapely.coverage_is_valid(g):
        bad = shapely.coverage_invalid_edges(g)
        n = int((~shapely.is_missing(bad) & ~shapely.is_empty(bad)).sum())
        print(f"  Warning: {n} catchments do not fit their neighbours exactly; "
              "their borders may simplify apart.", file=sys.stderr)
    g = shapely.coverage_simplify(g, SIMPLIFY_M)
    out = gdf.drop(columns="vpu")
    out["geometry"] = gpd.GeoSeries(g, index=gdf.index, crs="EPSG:5070").to_crs(gdf.crs)
    return out


def _snap_seams(g: "np.ndarray", vpu: "np.ndarray") -> "np.ndarray":
    """Snap each catchment that touches another VPU's to those neighbours (see simplify_catchments)."""
    import numpy as np
    import shapely

    a, b = shapely.STRtree(g).query(g, predicate="intersects")
    cross = vpu[a] != vpu[b]
    a, b = a[cross], b[cross]
    out = g.copy()
    if len(a) == 0:
        return out
    order = np.argsort(a, kind="stable")
    a, b = a[order], b[order]
    starts = np.flatnonzero(np.r_[True, a[1:] != a[:-1]])
    for s, e in zip(starts, np.r_[starts[1:], len(a)]):
        out[a[s]] = shapely.snap(g[a[s]], shapely.union_all(g[b[s:e]]), SNAP_M)
    return out


# ── HUC-8 outline ────────────────────────────────────────────────────────────

FABRIC = "https://api.water.usgs.gov/fabric/pygeoapi"


def huc8_geometry(huc8: str):
    """
    The NHDPlusV2 HUC-8 outline, from the USGS Hydrologic Geospatial Fabric
    service: one request, slow (about a minute) but small.
    """
    import json

    import shapely.geometry

    url = f"{FABRIC}/collections/nhdplusv2-huc08/items?f=json&08={huc8}&limit=5"
    with urllib.request.urlopen(url, timeout=600) as r:
        d = json.load(r)
    feats = [f for f in d.get("features", []) if f["properties"].get("08") == huc8]
    if not feats:
        raise ValueError(f"No HUC-8 boundary found for {huc8!r}")
    return shapely.geometry.shape(feats[0]["geometry"])

