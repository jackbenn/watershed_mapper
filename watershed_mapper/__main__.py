"""CLI entry point for watershed-mapper (NHDPlus vector pipeline)."""

from __future__ import annotations

import argparse
import os
import sys


def _parse_bbox(raw: list[str] | None) -> tuple[float, float, float, float] | None:
    """Parse and check a --bbox argument; exit with a message if it is invalid."""
    if not raw:
        return None
    try:
        parts = [float(x) for x in raw]
        if len(parts) != 4:
            raise ValueError
    except ValueError:
        print(
            "Error: --bbox requires exactly 4 floats: lon_min lat_min lon_max lat_max",
            file=sys.stderr,
        )
        raise SystemExit(1)
    lon_min, lat_min, lon_max, lat_max = parts
    if not (lon_min < lon_max and lat_min < lat_max):
        print(
            "Error: --bbox needs lon_min < lon_max and lat_min < lat_max",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return tuple(parts)


def _positive_int(raw: str) -> int:
    """argparse type: an integer of at least 1."""
    n = int(raw)
    if n < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, not {n}")
    return n


def _parse_crs(raw: str | None) -> str | None:
    """Check a --crs argument is something pyproj understands; exit if not."""
    if raw is None:
        return None
    import pyproj

    try:
        pyproj.CRS.from_user_input(raw)
    except pyproj.exceptions.CRSError as e:
        print(f"Error: --crs {raw!r} is not a recognised CRS: {e}", file=sys.stderr)
        raise SystemExit(1)
    return raw


def cmd_fetch(args: argparse.Namespace) -> None:
    from .fetch import fetch_region

    bbox = _parse_bbox(args.bbox)

    try:
        fetch_region(
            output_dir=args.output,
            huc=args.huc,
            bbox=bbox,
        )
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        raise SystemExit(2)


def cmd_render(args: argparse.Namespace) -> None:
    from .fetch import load_cached, load_downstream, load_elevation, load_forks
    from .orphans import find_orphan_attachments, print_orphan_stats
    from .network import build_network, print_stats
    from .adjacency import (
        build_adjacency, cache_key, load_edge_cache, save_edge_cache, recompute_distances,
    )
    from .render import vrender, view_extent, crop_to_extent, auto_crs, lonlat_bounds

    from .verbose import phase, print_bounds

    v = args.verbose
    bbox = _parse_bbox(args.bbox)
    crs = _parse_crs(args.crs)
    with phase("total", v):
        print("Loading cached data …", file=sys.stderr)
        with phase("load", v):
            flowlines, catchments, waterbodies = load_cached(args.data_dir)
            downstream = load_downstream(args.data_dir)
            forks = load_forks(args.data_dir)
        data_bounds = lonlat_bounds(catchments)
        if v:
            print_bounds("data", data_bounds)
        if crs is None:
            crs = auto_crs(bbox if bbox is not None else data_bounds)
        if v:
            print(f"[crs] {crs}", file=sys.stderr, flush=True)

        edges = None
        with phase("adjacency cache check", v):
            key = cache_key(args.data_dir)
            if not args.no_cache:
                edges = load_edge_cache(args.data_dir, key)
        if edges is not None:
            print(f"Using cached adjacency ({len(edges)} edges).", file=sys.stderr)
        else:
            print("Building adjacency …", file=sys.stderr)
            with phase("adjacency", v):
                edges = build_adjacency(catchments=catchments, workers=args.workers)
            if edges:
                with phase("adjacency cache write", v):
                    save_edge_cache(args.data_dir, key, edges)

        if not edges:
            print("No adjacency edges found. Check that catchments overlap the flowline network.", file=sys.stderr)
            raise SystemExit(1)

        with phase("orphans", v):
            reaches = set(flowlines["comid"].astype(int))
            if downstream is not None:
                reaches |= set(downstream["comid"].astype(int))
            if args.no_attach_orphans:
                orphans, ostats = find_orphan_attachments(
                    catchments, [], flowlines, reaches, None)
            else:
                orphans, ostats = find_orphan_attachments(
                    catchments, edges, flowlines, reaches, load_elevation(args.data_dir))

        print("Building reach network …", file=sys.stderr)
        with phase("network", v):
            net = build_network(
                flowlines, attach_sinks=not args.no_attach_sinks, downstream=downstream,
                forks=forks, water=waterbodies, orphans=orphans,
            )
        print_stats(net)
        _report_downstream(net, downstream)
        if forks is None:
            print(
                "Warning: no forks.csv, so water at a fork only follows the main "
                "branch. Run `watershed-mapper fetch` on this directory again to add it.",
                file=sys.stderr,
            )
        _report_sinks(net, args)
        if args.no_attach_orphans:
            if ostats["orphans"]:
                print(f"Orphans: {ostats['orphans']} catchments with no flowline, each "
                      "left on its own (--no-attach-orphans)", file=sys.stderr)
        else:
            print_orphan_stats(ostats)

        with phase("river distances", v):
            recompute_distances(edges, net)

        extent = None
        if bbox is not None:
            with phase("crop", v):
                extent = view_extent(bbox, crs)
                catchments, flowlines, waterbodies, edges = crop_to_extent(
                    extent, crs, catchments, flowlines, waterbodies, edges,
                )
            if v:
                print_bounds("view", bbox)
            if not edges:
                print("No adjacency edges inside --bbox; check it overlaps the data bounds.", file=sys.stderr)
                raise SystemExit(1)

        print(f"Rendering {len(edges)} edges → {args.output!r} …", file=sys.stderr)
        with phase("render", v):
            vrender(
                catchments=catchments,
                waterbodies=waterbodies,
                adj_edges=edges,
                output_path=args.output,
                flowlines=flowlines,
                width_px=args.width,
                height_px=args.height,
                threshold_pct=args.threshold_pct,
                threshold=args.line_threshold,
                top=args.line_top,
                max_width=args.line_max_width,
                width_exponent=args.width_exponent,
                flowline_width=args.flowline_width,
                smoothing=args.smoothing,
                crs=crs,
                extent=extent,
                verbose=v,
            )


def _report_downstream(net: dict, downstream) -> None:
    if downstream is None:
        print(
            "Warning: no downstream.csv, so rivers leaving the fetch box are "
            "drawn as separate watersheds. Run `watershed-mapper fetch` on "
            "this directory again to add it.",
            file=sys.stderr,
        )
        return
    n_beyond = len(net["parent"]) - net["n_drawn"] - net.get("n_orphans", 0)
    n_cut = int(downstream["lengthkm"].isna().sum())
    print(
        f"Downstream: {n_cut} rivers leaving the box traced through "
        f"{n_beyond} reaches beyond it",
        file=sys.stderr,
    )


def _report_sinks(net: dict, args: argparse.Namespace) -> None:
    import numpy as np

    if args.no_attach_sinks:
        return
    sinks = net["sinks"]
    if sinks is None:
        print(
            "Warning: flowlines.gpkg has no sink attributes, so interior sinks "
            "are drawn as separate watersheds. Run `watershed-mapper fetch` "
            "on this directory again to add them.",
            file=sys.stderr,
        )
        return
    gaps = np.array([g for _, _, g in sinks["attached"]])
    msg = f"Sinks: {len(gaps)} attached"
    if len(gaps):
        msg += f" (gap median {np.median(gaps):.2f} km, max {gaps.max():.2f} km)"
    msg += f", {sinks['coastal']} of them streams joined to the shoreline"
    msg += f"; {sinks['sea']} shoreline chain ends left alone"
    if sinks["no_target"]:
        msg += f", {sinks['no_target']} with nothing within reach"
    print(msg, file=sys.stderr)
    if args.verbose:
        ids = net["idx_to_comid"]
        for i, j, g in sorted(sinks["attached"], key=lambda t: -t[2]):
            print(f"  [sink] {ids[i]} → {ids[j]}  gap {g:.2f} km", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="watershed-mapper",
        description="Render watershed boundary maps from NHDPlus vector data.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # ── fetch ─────────────────────────────────────────────────────────────
    fetch_p = sub.add_parser(
        "fetch",
        help="Download and cache NHDPlus data for a region",
    )
    region = fetch_p.add_mutually_exclusive_group(required=True)
    region.add_argument(
        "--huc",
        metavar="HUC",
        help="8-digit HUC-8 code (e.g. 02040101); larger HUCs are WSHED-1",
    )
    region.add_argument(
        "--bbox",
        nargs=4,
        metavar=("LON_MIN", "LAT_MIN", "LON_MAX", "LAT_MAX"),
        help="Bounding box in WGS-84 degrees",
    )
    fetch_p.add_argument(
        "--output",
        default="data/",
        metavar="DIR",
        help="Directory to write cached GeoPackage files (default: data/)",
    )

    # ── render ────────────────────────────────────────────────────────────
    rend_p = sub.add_parser(
        "render",
        help="Render a vector watershed map from cached NHDPlus data",
    )
    rend_p.add_argument(
        "data_dir",
        help="Directory containing cached .gpkg files (from `fetch`)",
    )
    rend_p.add_argument(
        "--output", default=os.path.join("renders", "map.png"), metavar="FILE",
        help="Output PNG path (default: renders/map.png); missing folders are created",
    )
    rend_p.add_argument(
        "--width",  type=int, default=1600,
        help="Image width in pixels (default: 1600)",
    )
    rend_p.add_argument(
        "--height", type=int, default=1200,
        help="Image height in pixels (default: 1200)",
    )
    rend_p.add_argument(
        "--line-threshold", type=float, default=None, dest="line_threshold",
        metavar="T",
        help=(
            "River distance (km) below which lines are invisible. "
            "Overrides --threshold-pct."
        ),
    )
    rend_p.add_argument(
        "--line-top", type=float, default=None, dest="line_top", metavar="T",
        help=(
            "River distance (km) drawn at full width (default: the 99.9th "
            "percentile of the view). With --line-threshold, fixes the scale "
            "so two renders can be compared; `--verbose` prints both."
        ),
    )
    rend_p.add_argument(
        "--threshold-pct", type=float, default=60.0, dest="threshold_pct",
        metavar="PCT",
        help=(
            "Percentile of river distances below which lines are invisible (default: 60). "
            "Higher = sparser map (e.g. 80 shows only the larger divides). "
            "Lower = more faint lines, finer detail."
        ),
    )
    rend_p.add_argument(
        "--line-max-width", type=float, default=3.0, dest="line_max_width",
        metavar="W",
        help="Maximum rendered line width in points (default: 3.0)",
    )
    rend_p.add_argument(
        "--smoothing", type=int, default=2, metavar="N",
        help="Chaikin smoothing iterations (0 = off, default: 2)",
    )
    rend_p.add_argument(
        "--width-exponent", type=float, default=1.5, dest="width_exponent",
        metavar="E",
        help=(
            "Shape of the line-width curve (default: 1.5). 1 keeps more of "
            "the fine divides as faint texture; higher keeps only the main ones."
        ),
    )
    rend_p.add_argument(
        "--flowline-width", type=float, default=0.4, dest="flowline_width",
        metavar="W",
        help=(
            "Stroke width for river flowlines in points (default: 0.4). "
            "Set to 0 to hide flowlines entirely."
        ),
    )
    rend_p.add_argument(
        "--bbox",
        nargs=4,
        metavar=("LON_MIN", "LAT_MIN", "LON_MAX", "LAT_MAX"),
        help=(
            "Render only this WGS-84 box. Line-width defaults are computed "
            "from the edges in view. `--verbose` prints the data bounds in "
            "this form."
        ),
    )
    rend_p.add_argument(
        "--crs", default=None, metavar="CRS",
        help=(
            "Rendering projection: an EPSG code (e.g. EPSG:5070) or PROJ string. "
            "Default: Albers Equal Area centred on the data or --bbox view, "
            "so north is up"
        ),
    )
    rend_p.add_argument(
        "--no-attach-sinks", action="store_true", default=False, dest="no_attach_sinks",
        help=(
            "Draw interior sinks (reaches NHDPlus marks terminal, away from "
            "the sea) as separate watersheds, instead of joining each to the "
            "nearest reach outside it with the straight-line gap added"
        ),
    )
    rend_p.add_argument(
        "--no-attach-orphans", action="store_true", default=False, dest="no_attach_orphans",
        help=(
            "Draw each catchment with no flowline as a separate watershed, "
            "instead of attaching it to the neighbour it would spill into "
            "(the lowest; WSHED-40)"
        ),
    )
    rend_p.add_argument(
        "--workers", type=_positive_int, default=None, metavar="N",
        help=(
            "Threads for building the adjacency graph "
            "(default: one per core; 1 runs serially)"
        ),
    )
    rend_p.add_argument(
        "--no-cache", action="store_true", default=False, dest="no_cache",
        help=(
            "Rebuild the adjacency graph even if a valid cache exists "
            "(the fresh result is still written to the cache)"
        ),
    )
    rend_p.add_argument(
        "--verbose", "-v", action="store_true", default=False,
        help=(
            "Print per-phase timing and the data bounds (in the form "
            "--bbox takes) to stderr"
        ),
    )

    args = parser.parse_args()

    if args.command == "fetch":
        cmd_fetch(args)
    elif args.command == "render":
        cmd_render(args)


if __name__ == "__main__":
    main()
