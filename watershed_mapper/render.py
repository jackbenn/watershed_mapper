"""
Render a vector watershed map from adjacency edges to a PNG.

Line widths encode river distance: thin lines near confluences (low distance),
thick lines near watershed divides (high distance or inf for cross-watershed
boundaries).  The line-width mapping and Chaikin smoothing functions are
preserved from the raster render pipeline.
"""

from __future__ import annotations

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
import matplotlib.colors as mcolors


# ── Line-width mapping ─────────────────────────────────────────────────────────

DEFAULT_THRESHOLD_PCT = 60.0
DEFAULT_WIDTH_EXPONENT = 1.5

# The distance that gets full width. A high percentile rather than the
# maximum, so one extreme border does not set the scale for the whole map.
# Chosen on the Columbia box (WSHED-21), where 99.9 and the maximum looked
# alike; worth reviewing for larger-scale maps, where the very longest
# distances (across whole river systems or along the coast) may dominate.
TOP_PCT = 99.9

# Lines fade as they thin: opacity FADE_FLOOR at zero width, rising to 1 at
# full width, so fine divides read as texture behind the main ones.
FADE_FLOOR = 0.2
FADE_EXPONENT = 0.7


def _line_widths(
    distances: np.ndarray,
    threshold: float,
    top: float,
    max_width: float,
    exponent: float = DEFAULT_WIDTH_EXPONENT,
) -> np.ndarray:
    """
    Map river distances to line widths, evenly in log distance.

        f(d)     = clip(ln(d / threshold) / ln(top / threshold), 0, 1)
        width(d) = 0                      if d < threshold
                 = max_width × f(d)^exponent  otherwise

    Width rises from 0 at the threshold to max_width at top, so the range of
    widths spans the range of distances instead of saturating early: a main
    divide is visibly heavier than a tributary one. exponent > 1 thins the
    low end. np.inf distances get max_width.
    """
    widths = np.zeros_like(distances, dtype=np.float64)
    mask = (distances >= threshold) & (distances > 0)
    span = np.log(top / threshold) if top > threshold else 1.0
    f = np.clip(np.log(distances[mask] / threshold) / span, 0.0, 1.0)
    widths[mask] = max_width * f ** exponent
    return widths


def _line_alphas(widths: np.ndarray, max_width: float) -> np.ndarray:
    """Opacity for each line width: thin lines are fainter."""
    w = np.clip(np.asarray(widths, dtype=np.float64) / max_width, 0.0, 1.0)
    return FADE_FLOOR + (1.0 - FADE_FLOOR) * w ** FADE_EXPONENT


def _auto_params(
    distances: np.ndarray,
    threshold_pct: float = DEFAULT_THRESHOLD_PCT,
) -> tuple[float, float]:
    """
    (threshold, top): the threshold_pct and TOP_PCT percentiles of the finite
    distances, the distances at zero and full width.
    """
    finite = distances[np.isfinite(distances) & (distances > 0)]
    if len(finite) == 0:
        return 1.0, 2.0
    threshold = float(np.percentile(finite, threshold_pct))
    top = float(np.percentile(finite, TOP_PCT))
    return threshold, top


# ── Chaikin corner-cutting (copied from raster render.py) ────────────────────

def _chaikin_open(pts: list, pt_widths: list, iterations: int) -> tuple[list, list]:
    """Chaikin's algorithm for an open polyline. Endpoints are kept fixed."""
    for _ in range(iterations):
        if len(pts) <= 2:
            break
        n = len(pts)
        new_pts = [pts[0]]
        new_w   = [pt_widths[0]]
        for i in range(n - 1):
            p0, p1 = pts[i], pts[i + 1]
            w0, w1 = pt_widths[i], pt_widths[i + 1]
            Q  = (0.75*p0[0] + 0.25*p1[0],  0.75*p0[1] + 0.25*p1[1])
            R  = (0.25*p0[0] + 0.75*p1[0],  0.25*p0[1] + 0.75*p1[1])
            wQ = 0.75*w0 + 0.25*w1
            wR = 0.25*w0 + 0.75*w1
            if i == n - 2:
                new_pts.append(Q);        new_w.append(wQ)
                new_pts.append(pts[-1]);  new_w.append(pt_widths[-1])
            elif i == 0:
                new_pts.append(R);        new_w.append(wR)
            else:
                new_pts.append(Q);        new_w.append(wQ)
                new_pts.append(R);        new_w.append(wR)
        pts, pt_widths = new_pts, new_w
    return pts, pt_widths


def _chaikin_closed(pts: list, pt_widths: list, iterations: int) -> tuple[list, list]:
    """Chaikin's algorithm for a closed polyline (pts[0] == pts[-1])."""
    pts       = list(pts[:-1])
    pt_widths = list(pt_widths[:-1])
    for _ in range(iterations):
        n = len(pts)
        new_pts = []
        new_w   = []
        for i in range(n):
            p0, p1 = pts[i], pts[(i + 1) % n]
            w0, w1 = pt_widths[i], pt_widths[(i + 1) % n]
            new_pts += [
                (0.75*p0[0] + 0.25*p1[0],  0.75*p0[1] + 0.25*p1[1]),
                (0.25*p0[0] + 0.75*p1[0],  0.25*p0[1] + 0.75*p1[1]),
            ]
            new_w += [0.75*w0 + 0.25*w1,  0.25*w0 + 0.75*w1]
        pts, pt_widths = new_pts, new_w
    pts.append(pts[0])
    pt_widths.append(pt_widths[0])
    return pts, pt_widths


# ── Geometry helpers ──────────────────────────────────────────────────────────

def _geom_to_linestrings(geom) -> list:
    """
    Flatten a Shapely geometry (LineString, MultiLineString, GeometryCollection,
    or any mix) into a list of coordinate arrays, each shape (n, 2).
    """
    from shapely.geometry import LineString, MultiLineString, GeometryCollection

    results = []

    def _collect(g):
        if g is None or g.is_empty:
            return
        t = g.geom_type
        if t == "LineString":
            coords = np.array(g.coords)
            if len(coords) >= 2:
                results.append(coords)
        elif t in ("MultiLineString", "GeometryCollection"):
            for sub in g.geoms:
                _collect(sub)
        # Points and polygons are ignored

    _collect(geom)
    return results


def _apply_chaikin(
    coords: np.ndarray,
    width: float,
    smoothing: int,
) -> tuple[list, list]:
    """Apply Chaikin smoothing to a coordinate array; return (segments, widths)."""
    pts = [(float(x), float(y)) for x, y in coords]
    pt_widths = [width] * len(pts)

    is_closed = (pts[0] == pts[-1]) and len(pts) > 2
    if smoothing > 0:
        if is_closed:
            pts, pt_widths = _chaikin_closed(pts, pt_widths, smoothing)
        else:
            pts, pt_widths = _chaikin_open(pts, pt_widths, smoothing)

    segs   = [[pts[i], pts[i + 1]] for i in range(len(pts) - 1)]
    widths = [0.5 * (pt_widths[i] + pt_widths[i + 1]) for i in range(len(pts) - 1)]
    return segs, widths


# ── CRS / projection ──────────────────────────────────────────────────────────

def lonlat_bounds(gdf: "gpd.GeoDataFrame") -> tuple[float, float, float, float]:
    """Return (lon_min, lat_min, lon_max, lat_max) of a GeoDataFrame in WGS-84."""
    import pyproj

    minx, miny, maxx, maxy = gdf.total_bounds
    crs = gdf.crs or "EPSG:4326"
    if pyproj.CRS(crs).equals(pyproj.CRS("EPSG:4326")):
        return float(minx), float(miny), float(maxx), float(maxy)
    tr = pyproj.Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    return tuple(float(v) for v in tr.transform_bounds(minx, miny, maxx, maxy))


def auto_crs(bbox: tuple[float, float, float, float]) -> str:
    """
    Albers Equal Area projection centred on a WGS-84 box, so north is up
    along the central meridian through the middle of the map.

    Standard parallels follow the one-sixth rule: inset one sixth of the
    latitude range from each edge.  A box straddling the equator would give
    a degenerate cone, so it falls back to Lambert Azimuthal Equal Area.
    """
    lon_min, lat_min, lon_max, lat_max = bbox
    lon_0 = (lon_min + lon_max) / 2.0
    lat_0 = (lat_min + lat_max) / 2.0
    inset = (lat_max - lat_min) / 6.0
    lat_1, lat_2 = lat_min + inset, lat_max - inset
    if abs(lat_1 + lat_2) < 1.0:
        return f"+proj=laea +lat_0={lat_0:.4f} +lon_0={lon_0:.4f} +datum=WGS84 +units=m +no_defs"
    return (
        f"+proj=aea +lat_0={lat_0:.4f} +lon_0={lon_0:.4f} "
        f"+lat_1={lat_1:.4f} +lat_2={lat_2:.4f} +datum=WGS84 +units=m +no_defs"
    )


def _project_geodataframe(gdf: "gpd.GeoDataFrame", target_crs: str) -> "gpd.GeoDataFrame":
    import pyproj

    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    if not gdf.crs.equals(pyproj.CRS(target_crs)):
        gdf = gdf.to_crs(target_crs)
    return gdf


# ── Waterbody styling ─────────────────────────────────────────────────────────

# NHDPlus waterbody ftypes drawn beneath the boundary lines rather than over
# them: they are not open water, and borders running through them are real.
_ICE_FTYPES   = {"Ice Mass"}
_MARSH_FTYPES = {"SwampMarsh", "Playa"}


def _split_waterbodies(waterbodies: "gpd.GeoDataFrame") -> tuple:
    """Split into (open water, ice, marsh/playa) by ftype; all water if no ftype."""
    if "ftype" not in waterbodies.columns:
        return waterbodies, waterbodies.iloc[:0], waterbodies.iloc[:0]
    ft = waterbodies["ftype"]
    ice   = ft.isin(_ICE_FTYPES)
    marsh = ft.isin(_MARSH_FTYPES)
    return waterbodies[~ice & ~marsh], waterbodies[ice], waterbodies[marsh]


def fetch_box(catchments: "gpd.GeoDataFrame") -> tuple[float, float, float, float]:
    """
    The WGS-84 box the data was fetched with, recovered from the catchments.

    A bbox fetch keeps every catchment that touches the box, whole, so each
    one reaches at least to the box: the west edge is the least eastern
    extent of any catchment, and so on. Exact on the data tried (Columbia,
    Cincinnati), slightly inside the true box for a very small one. For a
    HUC fetch it is a box around the HUC.
    """
    b = catchments.to_crs("EPSG:4326").bounds
    return (float(b["maxx"].min()), float(b["maxy"].min()),
            float(b["minx"].max()), float(b["miny"].max()))


def _box_in_crs(bbox: tuple[float, float, float, float], crs: str):
    """A WGS-84 box as a densified polygon in crs (its edges curve)."""
    import pyproj
    import shapely
    from shapely.geometry import box

    tr = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    rect = shapely.segmentize(box(*bbox), max(bbox[2] - bbox[0], bbox[3] - bbox[1]) / 64)
    return shapely.transform(
        rect, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1]))
    )


# ── Cropping to a view ────────────────────────────────────────────────────────

def view_extent(
    bbox: tuple[float, float, float, float],
    crs: str,
) -> tuple[float, float, float, float]:
    """
    Projected rectangle (minx, miny, maxx, maxy) in crs that covers a WGS-84
    (lon_min, lat_min, lon_max, lat_max) box.  The box's edges are curved in
    most projections, so the rectangle is slightly larger than the box.
    """
    import pyproj

    tr = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    return tuple(float(v) for v in tr.transform_bounds(*bbox, densify_pts=64))


def crop_to_extent(
    extent: tuple[float, float, float, float],
    crs: str,
    catchments: "gpd.GeoDataFrame",
    flowlines: "gpd.GeoDataFrame | None",
    waterbodies: "gpd.GeoDataFrame | None",
    adj_edges: list,
) -> tuple:
    """
    Keep only features that intersect a projected extent.

    The extent is mapped back to the data's CRS as a densified polygon, so
    the test is done without projecting every feature.  Edge geometries are
    assumed to share the catchments' CRS.

    Returns (catchments, flowlines, waterbodies, adj_edges).
    """
    import shapely
    import pyproj
    from shapely.geometry import box

    src_crs = catchments.crs or "EPSG:4326"
    tr = pyproj.Transformer.from_crs(crs, src_crs, always_xy=True)
    rect = shapely.segmentize(box(*extent), (extent[2] - extent[0]) / 64)
    region = shapely.transform(
        rect, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1]))
    )

    def _crop(gdf):
        if gdf is None or len(gdf) == 0:
            return gdf
        idx = gdf.sindex.query(region, predicate="intersects")
        return gdf.iloc[np.sort(idx)]

    edge_geoms = np.array([e.geom for e in adj_edges], dtype=object)
    keep = np.flatnonzero(shapely.intersects(edge_geoms, region))
    return (
        _crop(catchments),
        _crop(flowlines),
        _crop(waterbodies),
        [adj_edges[i] for i in keep],
    )


# ── Main render function ──────────────────────────────────────────────────────

def vrender(
    catchments: "gpd.GeoDataFrame",
    waterbodies: "gpd.GeoDataFrame",
    adj_edges: list,                   # list[AdjEdge]
    output_path: str,
    flowlines: "gpd.GeoDataFrame | None" = None,
    width_px: int = 1600,
    height_px: int = 1200,
    threshold_pct: float = DEFAULT_THRESHOLD_PCT,
    threshold: float | None = None,
    max_width: float = 3.0,
    width_exponent: float = DEFAULT_WIDTH_EXPONENT,
    flowline_width: float = 0.4,
    crs: str | None = None,
    smoothing: int = 2,
    extent: tuple[float, float, float, float] | None = None,
    bg_color: str = "#e8e0d8",
    water_color: str = "#aac8e0",
    ice_color: str = "#f6f8f9",
    marsh_color: str = "#dde2d0",
    line_color: str = "black",
    verbose: bool = False,
) -> None:
    """
    Render watershed boundary lines over catchment polygons to a PNG.

    Parameters
    ----------
    catchments     : GeoDataFrame with featureid and geometry
    waterbodies    : GeoDataFrame with ftype and geometry.  Open water is
                     filled over the boundary lines, masking them; glaciers
                     and marshes/playas are tinted beneath the lines
    adj_edges      : list of AdjEdge from adjacency.build_adjacency()
    output_path    : destination PNG path
    width_px / height_px : output image size in pixels
    threshold_pct  : percentile of border distances below which lines are
                     invisible (default 60). Higher = sparser map.
    threshold      : override threshold_pct with an absolute distance (km)
    max_width      : maximum line width in points
    width_exponent : shape of the width curve (default 1.5); 1 keeps more
                     of the fine divides, higher keeps only the main ones
    flowline_width : flowline stroke width in points (0 = hidden)
    crs            : target projection for rendering (anything pyproj accepts);
                     default is auto_crs() centred on the catchments
    smoothing      : Chaikin iterations (0 = off)
    extent         : (minx, miny, maxx, maxy) view in crs; default is the
                     catchments' bounds
    bg_color       : background fill for land areas
    water_color    : fill for open water (lakes, reservoirs) and flowlines
    ice_color      : fill for glaciers (Ice Mass)
    marsh_color    : fill for marshes and playas
    line_color     : boundary line colour
    verbose        : print timing for each rendering step to stderr
    """
    import geopandas as gpd
    import shapely
    from shapely.ops import unary_union
    import pyproj
    from .verbose import Laps

    if not adj_edges:
        print("No adjacency edges; nothing to render.", flush=True)
        return

    lap = Laps(verbose)

    # ── Project to rendering CRS ──────────────────────────────────────────
    if crs is None:
        crs = auto_crs(lonlat_bounds(catchments))
    src_crs = catchments.crs or "EPSG:4326"
    data_box = _box_in_crs(fetch_box(catchments), crs)
    catchments  = _project_geodataframe(catchments.copy(), crs)
    if waterbodies is not None and len(waterbodies) > 0:
        waterbodies = _project_geodataframe(waterbodies.copy(), crs)
    else:
        waterbodies = None

    lap("project layers")

    # ── Compute line widths ───────────────────────────────────────────────
    dists = np.array([e.river_dist for e in adj_edges], dtype=np.float64)

    auto_thr, top = _auto_params(dists, threshold_pct)
    if threshold is None:
        threshold = auto_thr
    widths = _line_widths(dists, threshold, top, max_width, width_exponent)
    lap("widths")

    # ── Project visible edge geometries (in the original catchment CRS) ───
    visible = np.flatnonzero(widths > 0.0)
    _proj = pyproj.Transformer.from_crs(src_crs, crs, always_xy=True)

    def _project_coords(xy: np.ndarray) -> np.ndarray:
        x, y = _proj.transform(xy[:, 0], xy[:, 1])
        return np.column_stack([x, y])

    vis_geoms = shapely.transform(
        np.array([adj_edges[i].geom for i in visible], dtype=object),
        _project_coords,
    )
    vis_widths = widths[visible]
    lap(f"project edges ({len(visible)} of {len(adj_edges)} visible)")

    # ── Figure setup ──────────────────────────────────────────────────────
    dpi   = 100
    fig_w = width_px  / dpi
    fig_h = height_px / dpi

    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=dpi)
    ax.set_position([0, 0, 1, 1])
    ax.set_facecolor(bg_color)
    fig.patch.set_facecolor(bg_color)

    # ── Background: catchment union (land area) ───────────────────────────
    land = None
    try:
        land = unary_union(catchments["geometry"].values)
        if not land.is_empty:
            _draw_shapely(ax, land, facecolor=bg_color, edgecolor="none", zorder=0)
    except Exception:
        land = None
    lap("land union")

    # Water and flowlines are fetched whole, so they run past the data. Clip
    # them to the land plus the fetch box; the box keeps open water such as
    # Puget Sound that lies between catchments.
    from matplotlib.patches import PathPatch
    region = data_box if land is None or land.is_empty else land.union(data_box)
    clip = PathPatch(_shapely_path(region), transform=ax.transData)
    lap("clip region")

    # ── Glacier and marsh tints (beneath the boundary lines) ──────────────
    open_water = None
    if waterbodies is not None:
        open_water, ice, marsh = _split_waterbodies(waterbodies)
        for layer, color in ((marsh, marsh_color), (ice, ice_color)):
            for geom in layer["geometry"]:
                if geom is not None and not geom.is_empty:
                    _draw_shapely(ax, geom, facecolor=color, edgecolor="none", zorder=0.5,
                                  clip_path=clip)
    lap("ice and marsh")

    # ── Boundary lines (drawn first so water covers them) ─────────────────
    all_segs:   list = []
    all_widths: list = []

    for proj_geom, w in zip(vis_geoms, vis_widths):
        linestrings = _geom_to_linestrings(proj_geom)
        for coords in linestrings:
            if smoothing > 0:
                segs, seg_ws = _apply_chaikin(coords, w, smoothing)
            else:
                segs   = [[tuple(coords[i]), tuple(coords[i + 1])]
                          for i in range(len(coords) - 1)]
                seg_ws = [w] * len(segs)
            all_segs.extend(segs)
            all_widths.extend(seg_ws)

    if all_segs:
        rgb = mcolors.to_rgb(line_color)
        alphas = _line_alphas(all_widths, max_width)
        lc = LineCollection(
            all_segs, linewidths=all_widths, zorder=1,
            colors=np.column_stack([np.tile(rgb, (len(alphas), 1)), alphas]),
        )
        ax.add_collection(lc)
    lap("boundary lines")

    # ── Flowlines (river channels, drawn over boundary lines) ─────────────
    if flowlines is not None and len(flowlines) > 0 and flowline_width > 0:
        fl_proj = _project_geodataframe(flowlines.copy(), crs)
        fl_segs = []
        for geom in fl_proj["geometry"]:
            ls = _geom_to_linestrings(geom)
            for coords in ls:
                fl_segs.extend(
                    [[tuple(coords[i]), tuple(coords[i + 1])]
                     for i in range(len(coords) - 1)]
                )
        if fl_segs:
            fl_lc = LineCollection(
                fl_segs, linewidths=flowline_width, colors=water_color, zorder=2
            )
            fl_lc.set_clip_path(clip)
            ax.add_collection(fl_lc)
    lap("flowlines")

    # ── Open-water fills (drawn last to mask lines inside water) ──────────
    if open_water is not None and len(open_water) > 0:
        for geom in open_water["geometry"]:
            if geom is not None and not geom.is_empty:
                _draw_shapely(ax, geom, facecolor=water_color, edgecolor="none", zorder=3,
                              clip_path=clip)
    lap("open water")

    # ── Set axis limits from the view extent or catchment bounds ─────────
    bounds = extent if extent is not None else catchments.total_bounds
    ax.set_xlim(bounds[0], bounds[2])
    ax.set_ylim(bounds[1], bounds[3])
    ax.set_aspect("equal")
    ax.axis("off")

    fig.savefig(output_path, dpi=dpi, bbox_inches=None)
    plt.close(fig)
    lap("save")
    print(f"Saved {output_path}", flush=True)


# ── Shapely → matplotlib patch ────────────────────────────────────────────────

def _polygons(geom) -> list:
    """The polygons in a Polygon, MultiPolygon or GeometryCollection."""
    if geom.geom_type == "Polygon":
        return [geom]
    if geom.geom_type in ("MultiPolygon", "GeometryCollection"):
        return [p for g in geom.geoms for p in _polygons(g)]
    return []


def _shapely_path(geom) -> "Path":
    """One matplotlib Path for all of a geometry's polygons, holes included."""
    from matplotlib.path import Path

    verts: list = []
    codes: list = []
    for poly in _polygons(geom):
        for ring in (poly.exterior, *poly.interiors):
            pts = list(ring.coords)
            verts += pts
            codes += [Path.MOVETO] + [Path.LINETO] * (len(pts) - 2) + [Path.CLOSEPOLY]
    return Path(verts, codes)


def _draw_shapely(ax, geom, clip_path=None, **kwargs) -> None:
    """Draw a Shapely Polygon or MultiPolygon as a matplotlib patch."""
    import matplotlib.patches as mpatches

    for poly in _polygons(geom):
        try:
            patch = mpatches.PathPatch(_shapely_path(poly), **kwargs)
            if clip_path is not None:
                patch.set_clip_path(clip_path)
            ax.add_patch(patch)
        except Exception:
            pass
