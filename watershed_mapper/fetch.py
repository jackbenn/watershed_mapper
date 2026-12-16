"""Download and cache NHDPlus data for a region.

Data is fetched from USGS web services via pynhd and saved as GeoPackage
files in the specified output directory. Subsequent runs read from cache
without re-downloading.

Output files
------------
flowlines.gpkg    — NHDFlowline reaches with comid, tocomid, lengthkm, plus
                    terminal, ftype and totdasqkm from the NHDPlus VAA (used
                    to find interior sinks)
catchments.gpkg   — NHDPlusCatchment polygons with featureid (= comid)
waterbodies.gpkg  — NHDWaterbody polygons with ftype, fcode, areasqkm
downstream.csv    — where rivers leaving the box go: rows of comid, tocomid,
                    lengthkm tracing each cut-off reach through the VAA to
                    its NHDPlus terminal, with no geometry (lengthkm is blank
                    for the reaches inside the box, which flowlines.gpkg has)
areas.gpkg        — NHDArea water polygons (sea, bays, wide rivers) with
                    ftype, fcode, areasqkm
forks.csv         — the water links the comid/tocomid tree leaves out: rows of
                    comid, upcomid, one per minor branch of a fork (VAA
                    divergence = 2) and reach flowing into that fork (WSHED-41)

Running `fetch` again on an older directory adds whatever is missing: areas.gpkg,
downstream.csv, and the sink columns in flowlines.gpkg (the last two from
the cached VAA, with no new download).
"""

from __future__ import annotations

import os
import sys
from typing import Optional


# ── Public API ────────────────────────────────────────────────────────────────

def fetch_region(
    output_dir: str,
    huc: Optional[str] = None,
    bbox: Optional[tuple[float, float, float, float]] = None,
) -> None:
    """
    Download NHDPlus flowlines, catchments, and waterbodies for a region.

    Exactly one of `huc` or `bbox` must be provided.

    Parameters
    ----------
    output_dir : directory to write (and cache) the GeoPackage files
    huc        : HUC-8 code string (e.g. '02040101').
    bbox       : (lon_min, lat_min, lon_max, lat_max) in WGS-84 degrees
    """
    if (huc is None) == (bbox is None):
        raise ValueError("Provide exactly one of --huc or --bbox")

    try:
        import pynhd
        import geopandas as gpd
    except ImportError as e:
        print(f"Missing dependency: {e}. Run: pip install pynhd geopandas", file=sys.stderr)
        raise SystemExit(1)

    os.makedirs(output_dir, exist_ok=True)

    fl_path  = os.path.join(output_dir, "flowlines.gpkg")
    cat_path = os.path.join(output_dir, "catchments.gpkg")
    wb_path  = os.path.join(output_dir, "waterbodies.gpkg")

    area_path = os.path.join(output_dir, "areas.gpkg")

    geom = None
    if huc is not None:
        print(f"Looking up HUC-8 boundary for {huc!r} …", file=sys.stderr)
        geom = _huc8_geometry(huc, pynhd)

    if not os.path.exists(area_path):
        print("Fetching NHDArea water polygons …", file=sys.stderr)
        areas = _fetch_areas(pynhd, geom=geom, bbox=bbox)
        areas.to_file(area_path, driver="GPKG")
        print(f"Saved {len(areas)} area polygons → {area_path!r}", file=sys.stderr)

    cached = all(os.path.exists(p) for p in (fl_path, cat_path, wb_path))
    if cached:
        print(f"Cache found in {output_dir!r}; skipping download.", file=sys.stderr)
        _upgrade_flowlines(fl_path, pynhd)
        _upgrade_downstream(output_dir, pynhd)
        _upgrade_forks(output_dir, pynhd)
        return

    # ── Fetch the main layers ─────────────────────────────────────────────
    if huc is not None:
        print(f"Fetching NHDPlus data within HUC {huc!r} …", file=sys.stderr)
        flowlines, catchments, waterbodies = _fetch_by_geom(geom, pynhd)
    else:
        print(f"Fetching NHDPlus data for bbox {bbox} …", file=sys.stderr)
        flowlines, catchments, waterbodies = _fetch_by_bbox(bbox, pynhd)

    # ── Normalise columns ─────────────────────────────────────────────────
    flowlines  = _normalise_flowlines(flowlines)
    catchments = _normalise_catchments(catchments)
    if waterbodies is not None and len(waterbodies) > 0:
        waterbodies = _normalise_waterbodies(waterbodies)
    else:
        waterbodies = _empty_waterbodies(flowlines.crs)

    # ── Enrich from NHDPlus VAA (WFS omits topology) ─────────────────────
    vaa = pynhd.nhdplus_vaa()
    if flowlines["tocomid"].eq(0).all():
        print("Enriching topology from NHDPlus VAA …", file=sys.stderr)
        flowlines = _enrich_tocomid(flowlines, vaa)
    flowlines = _add_sink_attrs(flowlines, vaa)

    # ── Write GeoPackages ─────────────────────────────────────────────────
    downstream = _downstream_reaches(flowlines, vaa)
    _write_downstream(output_dir, downstream)
    _write_forks(output_dir, _fork_links(_all_comids(flowlines, downstream), vaa))
    flowlines.to_file(fl_path,   driver="GPKG")
    catchments.to_file(cat_path, driver="GPKG")
    waterbodies.to_file(wb_path, driver="GPKG")

    print(
        f"Saved {len(flowlines)} reaches, {len(catchments)} catchments, "
        f"{len(waterbodies)} waterbodies → {output_dir!r}",
        file=sys.stderr,
    )


# ── Geometry resolution ───────────────────────────────────────────────────────

def _huc8_geometry(huc: str, pynhd) -> "Polygon":
    """
    Fetch the WBD HUC-8 boundary polygon for a given HUC-8 code.
    Works for 8-digit HUC codes; pads shorter codes to 8 digits if needed.
    """
    huc8 = huc.ljust(8, "0")[:8]
    wd = pynhd.WaterData("huc08")
    gdf = wd.byid("huc8", huc8)
    if len(gdf) == 0:
        raise ValueError(f"No HUC-8 boundary found for {huc8!r}")
    return gdf.geometry.iloc[0]


def _fetch_by_geom(geom, pynhd) -> tuple:
    """Fetch NHDPlus data within a shapely geometry."""
    fl  = pynhd.WaterData("nhdflowline_network").bygeom(geom)
    cat = pynhd.WaterData("catchmentsp").bygeom(geom)
    try:
        wb = pynhd.WaterData("nhdwaterbody").bygeom(geom)
    except Exception:
        wb = None
    return fl, cat, wb


def _fetch_by_bbox(bbox: tuple[float, float, float, float], pynhd) -> tuple:
    """Fetch NHDPlus data within a WGS-84 bounding box."""
    fl  = pynhd.WaterData("nhdflowline_network").bybox(bbox)
    cat = pynhd.WaterData("catchmentsp").bybox(bbox)
    try:
        wb = pynhd.WaterData("nhdwaterbody").bybox(bbox)
    except Exception:
        wb = None
    return fl, cat, wb


# NHDArea feature types drawn as open water. Other NHDArea types (dams,
# locks, inundation areas, …) are not water surfaces and are left out.
_AREA_FTYPES = ("SeaOcean", "BayInlet", "StreamRiver")


def _fetch_areas(pynhd, geom=None, bbox=None) -> "gpd.GeoDataFrame":
    """Fetch NHDArea polygons for the sea, bays and wide rivers."""
    import geopandas as gpd

    wd = pynhd.WaterData("nhdarea")
    try:
        gdf = wd.bygeom(geom) if geom is not None else wd.bybox(bbox)
    except Exception as e:     # pynhd raises when the query matches nothing
        print(f"  No NHDArea polygons fetched ({type(e).__name__}).", file=sys.stderr)
        return _empty_waterbodies("EPSG:4326")
    gdf = _normalise_waterbodies(gdf)
    gdf = gdf[gdf["ftype"].isin(_AREA_FTYPES)].reset_index(drop=True)
    return gpd.GeoDataFrame(gdf, geometry="geometry", crs=gdf.crs)


# ── Topology enrichment via VAA ──────────────────────────────────────────────

def _enrich_tocomid(flowlines: "gpd.GeoDataFrame", vaa) -> "gpd.GeoDataFrame":
    """
    The WFS nhdflowline_network layer does not include tocomid.
    Reconstruct it from NHDPlus Value-Added Attributes via hydroseq/dnhydroseq.

    nhdplus_vaa() downloads the full US VAA (cached after first call).
    We filter to just our comids, build a hydroseq→comid lookup, then map
    dnhydroseq → tocomid.  Reaches whose downstream reach is outside the
    local network get tocomid=0 (treated as outlets).
    """
    our_comids = set(flowlines["comid"].astype(int))
    local = vaa[vaa["comid"].isin(our_comids)][["comid", "hydroseq", "dnhydroseq"]].copy()

    hs_to_comid: dict[int, int] = dict(zip(local["hydroseq"].astype(int), local["comid"].astype(int)))
    comid_to_tocomid: dict[int, int] = {}
    for _, row in local.iterrows():
        dn_hs = int(row["dnhydroseq"])
        comid_to_tocomid[int(row["comid"])] = hs_to_comid.get(dn_hs, 0)

    flowlines = flowlines.copy()
    flowlines["tocomid"] = flowlines["comid"].astype(int).map(comid_to_tocomid).fillna(0).astype(int)
    n_connected = int((flowlines["tocomid"] != 0).sum())
    print(f"  tocomid: {n_connected}/{len(flowlines)} reaches have a downstream neighbour", file=sys.stderr)
    return flowlines


SINK_COLUMNS = ("terminal", "ftype", "totdasqkm")


def _add_sink_attrs(flowlines: "gpd.GeoDataFrame", vaa) -> "gpd.GeoDataFrame":
    """
    Add the VAA columns that tell interior sinks apart from rivers cut off at
    the fetch-box edge (both have tocomid = 0):

    terminal  — 1 if NHDPlus has no downstream reach at all (dnhydroseq = 0)
    ftype     — reach type; 'Coastline' terminals drain to the sea
    totdasqkm — total upstream drainage area
    """
    local = vaa[vaa["comid"].isin(set(flowlines["comid"].astype(int)))]
    local = local.drop_duplicates("comid").set_index("comid")
    comid = flowlines["comid"].astype(int)
    flowlines = flowlines.copy()
    flowlines["terminal"]  = comid.map(local["dnhydroseq"].eq(0).astype(int)).fillna(0).astype(int)
    flowlines["ftype"]     = comid.map(local["ftype"]).fillna("").astype(str)
    flowlines["totdasqkm"] = comid.map(local["totdasqkm"]).astype(float)
    return flowlines


def _upgrade_flowlines(fl_path: str, pynhd) -> None:
    """Add the sink columns to a flowlines.gpkg written by an older version."""
    import geopandas as gpd

    flowlines = gpd.read_file(fl_path)
    if all(c in flowlines.columns for c in SINK_COLUMNS):
        return
    print("Adding sink attributes to flowlines.gpkg from NHDPlus VAA …", file=sys.stderr)
    flowlines = _add_sink_attrs(flowlines, pynhd.nhdplus_vaa())
    tmp = fl_path + ".tmp.gpkg"
    flowlines.to_file(tmp, driver="GPKG")
    os.replace(tmp, fl_path)
    n = int(((flowlines["terminal"] == 1) & (flowlines["tocomid"] == 0)).sum())
    print(f"  {n} NHDPlus terminals among {len(flowlines)} reaches", file=sys.stderr)


DOWNSTREAM_FILENAME = "downstream.csv"


def _downstream_reaches(flowlines: "gpd.GeoDataFrame", vaa) -> "pd.DataFrame":
    """
    Trace each reach whose downstream neighbour was not downloaded (tocomid
    = 0 but not an NHDPlus terminal) through the VAA until it reaches a
    terminal or comes back into the box (a shoreline chain can leave and
    re-enter it).

    Returns rows (comid, tocomid, lengthkm): one per cut reach, giving its
    real tocomid (lengthkm blank: flowlines.gpkg has it), and one per reach
    outside the box on the way, with its length. A terminal has tocomid 0.
    """
    import pandas as pd

    have = set(flowlines["comid"].astype(int))
    hs_to_comid = dict(zip(vaa["hydroseq"].astype(int), vaa["comid"].astype(int)))
    dn = dict(zip(vaa["comid"].astype(int), vaa["dnhydroseq"].astype(int)))
    length = dict(zip(vaa["comid"].astype(int), vaa["lengthkm"].astype(float)))

    def _next(c: int) -> int:
        return hs_to_comid.get(dn.get(c, 0), 0)

    rows: dict[int, tuple[int, float]] = {}
    cut = flowlines.loc[flowlines["tocomid"] == 0, "comid"].astype(int)
    for c in cut:
        x = _next(c)
        if x == 0:
            continue            # a real terminal (or nothing downstream in the VAA)
        rows[c] = (x, float("nan"))
        while x != 0 and x not in have and x not in rows:
            nxt = _next(x)
            rows[x] = (nxt, length.get(x, 0.0))
            x = nxt

    return pd.DataFrame(
        [(c, t, l) for c, (t, l) in rows.items()],
        columns=["comid", "tocomid", "lengthkm"],
    )


def _write_downstream(output_dir: str, df: "pd.DataFrame") -> None:
    path = os.path.join(output_dir, DOWNSTREAM_FILENAME)
    tmp = path + ".tmp"
    df.to_csv(tmp, index=False)
    os.replace(tmp, path)
    n_cut = int(df["lengthkm"].isna().sum())
    print(
        f"  {n_cut} reaches leaving the box traced through "
        f"{len(df) - n_cut} reaches beyond it → {path!r}",
        file=sys.stderr,
    )


def _upgrade_downstream(output_dir: str, pynhd) -> None:
    """Write downstream.csv for a data directory from an older version."""
    import geopandas as gpd

    if os.path.exists(os.path.join(output_dir, DOWNSTREAM_FILENAME)):
        return
    print("Tracing rivers that leave the box through NHDPlus VAA …", file=sys.stderr)
    flowlines = gpd.read_file(os.path.join(output_dir, "flowlines.gpkg"), ignore_geometry=True)
    _write_downstream(output_dir, _downstream_reaches(flowlines, pynhd.nhdplus_vaa()))


def load_downstream(output_dir: str) -> "Optional[pd.DataFrame]":
    """downstream.csv as a DataFrame, or None if this directory predates it."""
    import pandas as pd

    path = os.path.join(output_dir, DOWNSTREAM_FILENAME)
    if not os.path.exists(path):
        return None
    return pd.read_csv(path, dtype={"comid": "int64", "tocomid": "int64", "lengthkm": "float64"})


FORKS_FILENAME = "forks.csv"


def _all_comids(flowlines: "gpd.GeoDataFrame", downstream: "Optional[pd.DataFrame]") -> set[int]:
    """The reaches the network is built from: the flowlines plus the ones traced beyond the box."""
    have = set(flowlines["comid"].astype(int))
    if downstream is not None and len(downstream):
        have |= set(downstream["comid"].astype(int))
    return have


def _fork_links(comids: set[int], vaa) -> "pd.DataFrame":
    """
    The links the tocomid tree leaves out at forks (WSHED-41).

    At a fork NHDPlus gives each reach flowing in one tocomid, the main
    branch (divergence 1); the minor branch (divergence 2) gets no upstream
    at all. Returns rows (comid, upcomid): each minor branch among `comids`
    with each reach flowing into its fork, wherever that reach is.
    """
    import pandas as pd

    minor = vaa[(vaa["divergence"] == 2) & vaa["comid"].isin(comids)][["comid", "fromnode"]]
    into = vaa[["comid", "tonode"]].rename(columns={"comid": "upcomid", "tonode": "fromnode"})
    links = minor.merge(into, on="fromnode")
    links = links[links["upcomid"] != links["comid"]]
    return links[["comid", "upcomid"]].astype("int64").drop_duplicates().reset_index(drop=True)


def _write_forks(output_dir: str, df: "pd.DataFrame") -> None:
    path = os.path.join(output_dir, FORKS_FILENAME)
    tmp = path + ".tmp"
    df.to_csv(tmp, index=False)
    os.replace(tmp, path)
    print(
        f"  {df['comid'].nunique()} minor branches at forks, "
        f"{len(df)} links → {path!r}",
        file=sys.stderr,
    )


def _upgrade_forks(output_dir: str, pynhd) -> None:
    """Write forks.csv for a data directory from an older version."""
    import geopandas as gpd

    if os.path.exists(os.path.join(output_dir, FORKS_FILENAME)):
        return
    print("Finding forks in NHDPlus VAA …", file=sys.stderr)
    flowlines = gpd.read_file(os.path.join(output_dir, "flowlines.gpkg"), ignore_geometry=True)
    comids = _all_comids(flowlines, load_downstream(output_dir))
    _write_forks(output_dir, _fork_links(comids, pynhd.nhdplus_vaa()))


def load_forks(output_dir: str) -> "Optional[pd.DataFrame]":
    """forks.csv as a DataFrame, or None if this directory predates it."""
    import pandas as pd

    path = os.path.join(output_dir, FORKS_FILENAME)
    if not os.path.exists(path):
        return None
    return pd.read_csv(path, dtype={"comid": "int64", "upcomid": "int64"})


# ── Column normalisation ──────────────────────────────────────────────────────

def _normalise_flowlines(gdf: "gpd.GeoDataFrame") -> "gpd.GeoDataFrame":
    """Ensure required columns: comid, tocomid, lengthkm, geometry."""
    gdf = gdf.copy()
    cols_lower = {c.lower(): c for c in gdf.columns}

    for target in ("comid", "tocomid", "lengthkm"):
        if target not in gdf.columns and target in cols_lower:
            gdf = gdf.rename(columns={cols_lower[target]: target})

    if "tocomid" not in gdf.columns:
        gdf["tocomid"] = 0

    gdf["comid"]   = gdf["comid"].astype(int)
    gdf["tocomid"] = gdf["tocomid"].fillna(0).astype(int)

    if "lengthkm" not in gdf.columns:
        # Fall back to computing from geometry (projected)
        gdf["lengthkm"] = gdf["geometry"].to_crs("EPSG:5070").length / 1000.0

    keep = [c for c in ("comid", "tocomid", "lengthkm", "geometry") if c in gdf.columns]
    return gdf[keep]


def _normalise_catchments(gdf: "gpd.GeoDataFrame") -> "gpd.GeoDataFrame":
    """Ensure required columns: featureid (int), geometry."""
    gdf = gdf.copy()
    cols_lower = {c.lower(): c for c in gdf.columns}

    if "featureid" not in gdf.columns:
        for alias in ("featureid", "comid", "reachcode"):
            if alias in cols_lower:
                gdf = gdf.rename(columns={cols_lower[alias]: "featureid"})
                break

    gdf["featureid"] = gdf["featureid"].astype(int)

    keep = [c for c in ("featureid", "geometry") if c in gdf.columns]
    return gdf[keep]


def _normalise_waterbodies(gdf: "gpd.GeoDataFrame") -> "gpd.GeoDataFrame":
    """Ensure required columns: ftype, fcode, areasqkm, geometry."""
    gdf = gdf.copy()
    cols_lower = {c.lower(): c for c in gdf.columns}

    for target in ("ftype", "fcode", "areasqkm"):
        if target not in gdf.columns and target in cols_lower:
            gdf = gdf.rename(columns={cols_lower[target]: target})

    # ftype is a string (e.g. "LakePond"); fcode is numeric
    if "ftype" in gdf.columns:
        gdf["ftype"] = gdf["ftype"].fillna("").astype(str)
    if "fcode" in gdf.columns:
        gdf["fcode"] = gdf["fcode"].fillna(0).astype(int)

    if "areasqkm" not in gdf.columns:
        gdf["areasqkm"] = gdf["geometry"].to_crs("EPSG:6933").area / 1e6

    keep = [c for c in ("ftype", "fcode", "areasqkm", "geometry") if c in gdf.columns]
    return gdf[keep]


def _empty_waterbodies(crs) -> "gpd.GeoDataFrame":
    import geopandas as gpd
    gdf = gpd.GeoDataFrame(
        columns=["ftype", "fcode", "areasqkm", "geometry"],
        geometry="geometry",
    )
    if crs is not None:
        gdf = gdf.set_crs(crs)
    return gdf


# ── Cache-read helpers (used by other modules) ────────────────────────────────

def load_cached(output_dir: str) -> tuple:
    """
    Load GeoPackage files written by fetch_region().
    Returns (flowlines, catchments, waterbodies) as GeoDataFrames.

    The waterbodies frame also includes the NHDArea polygons from areas.gpkg
    (sea, bays, wide rivers) when that file exists; their ftype tells them
    apart.
    """
    try:
        import geopandas as gpd
    except ImportError as e:
        print(f"Missing dependency: {e}", file=sys.stderr)
        raise SystemExit(1)

    fl_path  = os.path.join(output_dir, "flowlines.gpkg")
    cat_path = os.path.join(output_dir, "catchments.gpkg")
    wb_path  = os.path.join(output_dir, "waterbodies.gpkg")

    for p in (fl_path, cat_path):
        if not os.path.exists(p):
            print(
                f"Cache file not found: {p!r}. Run `watershed-mapper fetch` first.",
                file=sys.stderr,
            )
            raise SystemExit(1)

    flowlines   = gpd.read_file(fl_path)
    catchments  = gpd.read_file(cat_path)
    waterbodies = gpd.read_file(wb_path) if os.path.exists(wb_path) else gpd.GeoDataFrame()

    area_path = os.path.join(output_dir, "areas.gpkg")
    if os.path.exists(area_path):
        import pandas as pd
        areas = gpd.read_file(area_path)
        if len(areas) > 0:
            if len(waterbodies) == 0:
                waterbodies = areas
            else:
                areas = areas.to_crs(waterbodies.crs) if areas.crs != waterbodies.crs else areas
                waterbodies = gpd.GeoDataFrame(
                    pd.concat([waterbodies, areas], ignore_index=True),
                    geometry="geometry", crs=waterbodies.crs,
                )

    return flowlines, catchments, waterbodies
