# Backlog — watershed_mapper

Prefix: WSHED · Next ID: 49 · Schema: v1

Ideas and next steps, one item per `##` section. Not commitments. Items keep
their ID forever and never move; `Status` and `Priority` carry what the old
grouping and ordering used to carry.

## [WSHED-1] Multi-HUC stitching

- **Status:** ready
- **Priority:** P2
- **Size:** multi
- **Depends on:** none
- **Tags:** data, fetch

`fetch` currently downloads one HUC-8 or one bounding box at a time.
Supporting a list of HUCs (or a HUC-4/HUC-2 code that expands to its
constituent HUC-8s) and merging the resulting GeoPackages would make it easy
to render full river basins without manually picking a bbox.

### Acceptance criteria
- [ ] `fetch` accepts more than one HUC-8 code in a single invocation
- [ ] A HUC-4 or HUC-2 code expands to its constituent HUC-8s
- [ ] The merged GeoPackage renders equivalently to a single-HUC fetch

## [WSHED-2] Warn when a bbox clips catchments mid-polygon

- **Status:** ready
- **Priority:** P3
- **Size:** session
- **Depends on:** none
- **Tags:** data, fetch

A bbox fetch clips catchment polygons at the box edge, producing a ragged
diagonal boundary (visible on the Columbia map). A HUC-based fetch always
produces clean watershed-aligned edges. Detecting and warning when a bbox
clips catchments mid-polygon is the useful first step; actually cleaning the
boundary is a larger job and not in scope here.

### Acceptance criteria
- [ ] A bbox fetch that clips catchments emits a warning naming the count
- [ ] A HUC-based fetch, and a bbox that happens to clip nothing, stay silent

## [WSHED-3] Incremental cache for the adjacency graph

- **Status:** done
- **Priority:** P2
- **Size:** session
- **Depends on:** none
- **Tags:** data, performance
- **Related:** WSHED-23, WSHED-24
- **Commits:** 4aafc20

Re-running `render` recomputes the full adjacency and distance graph from
scratch each time. Caching the edge list (`AdjEdge` pickled alongside the
gpkg files) would make iterating on rendering parameters much faster.

### Acceptance criteria
- [x] The edge list is written beside the source gpkg files after a build
- [x] A second `render` with unchanged inputs reuses the cache instead of rebuilding
- [x] Changed input data invalidates the cache rather than being silently reused

### Notes
- 2026-10-10: On `data/columbia` (32,661 catchments, 93,005 edges) the
  adjacency build takes 24 s. The render stage was not timed; its
  `unary_union` over all catchments and pure-Python Chaikin loop may cost as
  much. Measure each phase (WSHED-23) before assuming the cache is the whole
  win.
- 2026-10-10: `render -v` on Columbia, total 150 s: load 1.5, network 0.4,
  adjacency 22.4, then render 125.8 — project 63.7, land union 8.6,
  boundary lines (Chaikin) 27.0, flowlines 13.4, waterbodies 5.4, save 7.1.
  Caching adjacency alone saves ~15% of a render. Projection is the
  largest single cost (see WSHED-19).
- 2026-10-10: Done. Cache is `adjacency.pkl`, keyed on a SHA-256 of the
  three gpkg files, `--lake-threshold` and `CACHE_VERSION` (bump it when
  `build_adjacency` output changes). One slot per data dir. `--no-cache`
  forces a rebuild. Columbia: 150 s → 71 s on a cached run, combined with
  WSHED-19. Remaining cost is rendering: Chaikin 28 s, flowlines 14 s,
  land union 9 s, save 8 s, waterbodies 5–8 s.

## [WSHED-4] Shoreline ring-distance (Phase 2)

- **Status:** idea
- **Priority:** P3
- **Size:** multi
- **Depends on:** none
- **Tags:** algorithm

Currently, pairs of catchments whose shared boundary crosses a waterbody are
dropped entirely, and the waterbody fill masks the gap. For narrow isthmuses
or inlets this produces a flat opaque stripe where a gradient would be more
informative.

An alternative: compute river distance around the shoreline ring (following
the lake boundary) so that opposite-bank catchments get a large but finite
distance rather than infinity.

### Notes
- 2026-10-10: Premise changed by WSHED-25. Borders crossing water are no
  longer dropped and opposite-bank pairs keep their real (finite) river
  distance, hidden under the lake fill. What remains of this item is whether
  lake shores or narrow inlets should be drawn differently at all.

## [WSHED-5] Stream-order weighting of river distance

- **Status:** idea
- **Priority:** P3
- **Size:** session
- **Depends on:** none
- **Tags:** algorithm
- **Related:** WSHED-22

River distance counts all reaches equally by length. Weighting by Strahler or
Shreve stream order so that larger rivers "count more" per km might produce a
more visually intuitive gradient, with main-stem crossings reading as stronger
divides than crossing a headwater tributary.

Shares a prerequisite with WSHED-10 (stream order available from the NHDPlus
attributes) but neither blocks the other.

### Notes
- 2026-10-10: Of uncertain value. River distance already makes the divide
  between two large tributaries long, since their water meets far downstream;
  weighting mostly stretches the scale further. WSHED-22 (weight by the order
  of the confluence reach instead of distance) is the more promising variant.

## [WSHED-9] SVG output

- **Status:** ready
- **Priority:** P2
- **Size:** session
- **Depends on:** none
- **Tags:** rendering, output
- **Related:** WSHED-24

The current pipeline is all vector geometry internally; emitting SVG instead
of (or alongside) PNG would give lossless output that scales to any size and
can be edited in Illustrator/Inkscape.

### Acceptance criteria
- [ ] `render` can emit SVG, chosen by output extension or an explicit flag
- [ ] The SVG opens in Inkscape with lines as editable paths, not a raster embed
- [ ] PNG output is unchanged

### Notes
- 2026-10-10: The motivating problem is that zooming into the PNG shows
  pixels. SVG fixes that, but stroke widths scale with zoom, so the ratio of
  line width to gap — and so the busyness — is the same at every zoom. For
  seeing finer structure, a cropped re-render (WSHED-24) is the tool; a custom
  writer using `vector-effect="non-scaling-stroke"` is a possible extra.
  File size is a concern: Columbia has ~93k edges, multiplied into many more
  segments by Chaikin smoothing. Grouping segments into one `<path>` per edge
  (or per width bucket) rather than one element per segment would help.

## [WSHED-10] Flowline width by stream order

- **Status:** ready
- **Priority:** P3
- **Size:** session
- **Depends on:** none
- **Tags:** rendering

Flowlines are currently uniform width. Encoding Strahler order or upstream
drainage area as stroke width would make the river hierarchy visible at a
glance and give the map a more traditional look.

### Acceptance criteria
- [ ] Flowline stroke width derives from stream order or drainage area
- [ ] The mapping is tunable, and uniform width remains available

## [WSHED-11] Elevation / hillshade background

- **Status:** idea
- **Priority:** P4
- **Size:** multi
- **Depends on:** none
- **Tags:** rendering, data

A DEM-derived hillshade or hypsometric tint behind the watershed lines would
add terrain context. Could be fetched from 3DEP/SRTM for the same bbox.

Note this reintroduces a raster fetch and a raster dependency to a pipeline
that is currently all-vector — worth weighing before starting.

## [WSHED-12] Cartographic extras

- **Status:** ready
- **Priority:** P4
- **Size:** session
- **Depends on:** none
- **Tags:** rendering

Scale bar, north arrow, basic title/attribution. Low priority but useful for
sharing output images.

### Acceptance criteria
- [ ] Scale bar, north arrow, and title/attribution can each be turned on
- [ ] Each is correct for the active CRS and extent
- [ ] All default to off, so existing output is unchanged

## [WSHED-14] Distance distribution preview

- **Status:** ready
- **Priority:** P2
- **Size:** session
- **Depends on:** none
- **Tags:** ux, cli

Before committing to a full render, print (or plot) a histogram of finite
river distances and show where the current `--threshold-pct` falls. Would make
tuning the threshold much less of a guess-and-check process.

### Acceptance criteria
- [ ] A flag prints the distribution of finite river distances without rendering
- [ ] The position of the current `--threshold-pct` is marked
- [ ] It runs off the cached adjacency graph when one exists (see WSHED-3)

## [WSHED-15] Progress bar for adjacency and intersection

- **Status:** done
- **Priority:** P3
- **Size:** quick
- **Depends on:** none
- **Tags:** ux

The adjacency spatial join and geometry intersection loop are the slow steps
on large regions. A simple tqdm progress bar would make the wait less opaque.

### Acceptance criteria
- [x] Both slow phases report progress
- [x] Output stays sane when not attached to a TTY

### Notes
- 2026-11-28: one tqdm bar per phase on stderr ("touching", counted in
  catchments; "boundaries", in pairs), updated as `_map_chunks` chunks
  finish, at least 64 chunks so it moves smoothly even with one worker.
  `disable=None` hides it when stderr is not a terminal, so piped output has
  no carriage returns; `leave=False` clears it before the next message.
  Adds `tqdm` to the dependencies. Output is unchanged: edges still match
  the old serial code exactly, and 1- and 8-worker renders are identical.

## [WSHED-16] `--crs` option

- **Status:** done
- **Priority:** P3
- **Size:** session
- **Depends on:** none
- **Tags:** ux, cli
- **Commits:** 5803371

The rendering CRS is hardcoded to Albers CONUS (EPSG:5070), which distorts
non-CONUS regions. Exposing `--crs` and auto-detecting a sensible default from
the data extent would support Alaska, Canada, and international data.

### Acceptance criteria
- [x] `--crs` overrides the rendering CRS
- [x] With no flag, a default is chosen from the data extent
- [x] The default is an Albers projection centred on the data (or the
  `--bbox` view), so north is up at the centre of the map

### Notes
- 2026-10-10: EPSG:5070 also rotates CONUS maps: north is up only on its
  central meridian (96°W), and rotates by about 0.6 × the longitude offset —
  roughly 15° for Columbia at 121°W. Criterion changed from "CONUS data still
  lands on EPSG:5070" to a centred Albers default, with Jack's sign-off.
- 2026-10-10: Done. Centred Albers (one-sixth-rule parallels; LAEA if the
  view straddles the equator). `--crs EPSG:5070` reproduces old output
  byte-for-byte. `-v` prints the projection in use.

## [WSHED-18] Parallelise the adjacency loop

- **Status:** done
- **Priority:** P3
- **Size:** session
- **Depends on:** none
- **Tags:** performance
- **Commits:** bba5506

The per-pair geometry intersection (`boundary.intersection`) is the bottleneck
for large regions. It is embarrassingly parallel and could be distributed
across cores with `multiprocessing` or `joblib`.

### Acceptance criteria
- [x] The intersection loop runs across multiple cores
- [x] Output is identical to the serial path on the same input
- [x] Worker count is configurable, and 1 worker reproduces the serial path

### Notes
- 2026-11-28: done with threads, not processes: shapely 2's vectorised
  functions release the GIL inside GEOS, so a `ThreadPoolExecutor` over
  index chunks scales without pickling geometries. The `touches` query
  (`STRtree`, replacing `gpd.sjoin`) was as slow as the intersections and is
  threaded the same way. `render --workers N`, default one per core.
- 2026-11-28: Columbia adjacency build 12.6 s → 3.3 s at 8 workers (10.1 s at
  1; the M1 has 4 performance and 4 efficiency cores); uncached render
  ~26 s → 9 s. Against the old serial code on Columbia and Cincinnati: same
  pairs, `equals_exact` geometries and equal distances, at 1 and 8 workers.
  Edges are now sorted by (comid_a, comid_b) rather than in sjoin order, so
  translucent lines stack in a different order: up to 3/255 in 14,043 pixels.
  1- and 8-worker renders are byte-identical.

## [WSHED-19] Lazy geometry projection

- **Status:** done
- **Priority:** P4
- **Size:** quick
- **Depends on:** none
- **Tags:** performance
- **Commits:** 4aafc20

All edge geometries are projected to the rendering CRS at render time even if
many will be filtered out (zero width). Projecting only the visible edges
would save some work on sparse maps.

### Acceptance criteria
- [x] Only edges that survive filtering are projected
- [x] Rendered output is unchanged

### Notes
- 2026-10-10: Projection takes 64 s of a 150 s Columbia render — the largest
  single phase. Besides projecting only visible edges, the per-edge
  `shapely_transform` with a Python callback could be replaced by a
  vectorized transform (`GeoSeries.to_crs`, or projecting once and caching
  projected geometry with WSHED-3).
- 2026-10-10: Done. Visible edges are projected in one vectorized
  `shapely.transform` call after widths are computed. Columbia: 64 s → 0.9 s
  (both layer and edge projection); output byte-identical.

## [WSHED-21] Scale-aware automatic line-width defaults

- **Status:** done
- **Priority:** P2
- **Size:** session
- **Depends on:** none
- **Tags:** rendering, algorithm
- **Related:** WSHED-14, WSHED-22
- **Commits:** 25fe430

Default renders are far too busy, with most visible borders at roughly the
same heaviness. Find automatic defaults that give a readable map whatever the
region, extent and output size.

Measured on `data/columbia` at 1600×1200 (2026-10-10):

- `--threshold-pct 50` draws 63% of all boundary length.
- Visible widths, length-weighted, log mode: 25th/50th/75th/90th percentile =
  0.85 / 1.59 / 2.35 / 2.8 pt (of max 3.0).
- A typical catchment is ~3 km across, about 4 px at this scale — the same as
  a 3 pt line, so drawn lines merge into texture.

Root cause: the threshold is a percentile and width is in absolute points,
so neither knows the map scale. Candidates to try:

1. **Ink budget** — choose the threshold so drawn length × width covers a
   target fraction (say 10–15%) of land area in output pixels.
2. **Rank-based widths** — spread widths by percentile among visible edges
   instead of a saturating exponential.
3. Scale `max_width` to typical catchment spacing in pixels.

**Linear vs log:** the four `temp-{linear,log}-{50,80}.png` renders look
nearly identical — only 2.1% (at 50) and 0.9% (at 80) of pixels differ by
more than 30 grey levels. Not a bug: `_auto_params` calibrates both modes so
the half-width point falls at the median of visible distances, so they differ
only in the tails. Whether `--linear` is worth keeping is part of this
question.

Output: a recommended default (and a new or revised implementation item), with
comparison renders on at least the small HUC and Columbia.

### Notes
- 2026-11-28: Resolved, with Jack choosing from comparison renders of
  `data/columbia/ --bbox -123.1129 47 -120 48` at `--threshold-pct` 80 and 60.
  The real problem was saturation: `max_width × (1 − e^−x)` with half width
  at the midpoint percentile (~11 km on Columbia) put everything above
  ~50 km at 2.5–3 pt, so the Columbia–Puget divide (~3,000 km) looked like
  any other. Linear mode was pinned to the same two points, hence nearly
  identical. Chosen: width linear in log distance from the threshold (0) to
  the 99.9th-percentile distance (full width; the maximum looked the same,
  and a code comment flags it for review on larger-scale maps), raised to
  exponent 1.5 (`--width-exponent`, 1 kept as the option for more fine
  texture); lines fade to 20% opacity as they thin; default threshold 60.
  `--linear` dropped. No implementation item was needed: done directly.
  Candidates 1–3 above (ink budget, rank-based widths, scaling `max_width`)
  were not tried.

## [WSHED-22] Line weight from stream order at the confluence

- **Status:** idea
- **Priority:** unknown
- **Size:** session
- **Depends on:** none
- **Tags:** algorithm, rendering
- **Related:** WSHED-5, WSHED-10, WSHED-21

An alternative metric to river distance: weight each boundary by the Strahler
order (or log drainage area) of the reach where the two catchments' water
first meets — the LCA reach, which is already computed. Two gullies that join
immediately give order 2 (hairline); two major tributaries of the Columbia give
7–8 (heavy); different watersheds give the maximum.

Order is a small integer, which may make scale-independent defaults simple:
draw orders ≥ (max order present − k), one width step per order.

`streamorde` and `totdasqkm` are in the cached NHDPlus VAA; `fetch.py`
currently keeps only `hydroseq`/`dnhydroseq` from it.

## [WSHED-23] `--verbose` flag with timing and data bounds

- **Status:** done
- **Priority:** unknown
- **Size:** quick
- **Depends on:** none
- **Tags:** cli, ux, logging
- **Related:** WSHED-3, WSHED-14, WSHED-24
- **Commits:** 19bd1aa

A `--verbose` flag that prints timing for each phase (load, network,
adjacency, render) and the bounding box of the loaded data. The bounds should
be printed in the same form `--bbox` takes (`LON_MIN LAT_MIN LON_MAX
LAT_MAX`) so they can be copied and tweaked. More diagnostics may be added
later. Without the flag, output is unchanged.

### Acceptance criteria
- [x] `--verbose` prints per-phase timing
- [x] `--verbose` prints the data bounds as a line pasteable after `--bbox`
- [x] Without `--verbose`, output is unchanged

## [WSHED-24] `render --bbox` to crop to a sub-region

- **Status:** done
- **Priority:** unknown
- **Size:** session
- **Depends on:** none
- **Tags:** rendering, cli
- **Related:** WSHED-3, WSHED-9, WSHED-21, WSHED-23
- **Commits:** 757c56c

Render only a sub-region of the cached data, with automatic parameters
recomputed for the cropped view, so zooming in reveals finer structure rather
than magnifying the same lines. Takes the same `LON_MIN LAT_MIN LON_MAX
LAT_MAX` form as `fetch --bbox`, so bounds printed by WSHED-23 can be pasted
and tweaked. Fast iteration benefits from WSHED-3.

### Acceptance criteria
- [x] `render --bbox` limits the rendered extent to the box
- [x] Auto threshold and widths are computed from edges inside the box only

### Notes
- 2026-10-10: Done. The box defines the view as the projected rectangle
  covering it, so the frame is filled rather than showing a tilted box with
  empty corners. A Rainier crop of Columbia renders in 5.6 s with the cache,
  and is far more legible than the full map, which supports WSHED-21's
  density diagnosis. The figure keeps its `--width`/`--height`, so a box
  with a different aspect ratio is letterboxed.

## [WSHED-25] Waterbody handling: `--lake-threshold` ignored, all types treated as lakes

- **Status:** done
- **Priority:** unknown
- **Size:** session
- **Depends on:** none
- **Tags:** algorithm, rendering, bug
- **Commits:** 615c5e9

`build_adjacency` skips every pair whose shared boundary touches *any*
waterbody; `lake_threshold_km2` is accepted but never used, and
`_large_lake_geoms` is never called. The module docstring says large-lake
pairs get `river_dist = inf`, and the README says their shared coastline
appears as a strong divide — neither happens. Decide the intended behaviour,
then make code, docstring and README agree.

**Waterbody types.** The rule also ignores `ftype`. NHDPlus waterbodies
include glaciers (`Ice Mass`), marshes (`SwampMarsh`) and playas as well as
`LakePond` and `Reservoir`; in `data/columbia` there are 2,596 LakePond,
193 SwampMarsh, 111 Ice Mass (136 km²), 48 Reservoir and 1 Playa. All are
treated as lakes: borders touching them are dropped and they are filled blue
over the lines. On Mount Rainier, 21 Ice Mass polygons (92 km²) erase the
ridges between glacier-fed valleys, leaving a blank blue starburst.

Proposed direction: only lakes and reservoirs hide borders; glaciers,
marshes and playas are ignored by the adjacency rule. Glaciers may still be
drawn, as a pale fill *under* the boundary lines.

### Notes
- 2026-10-10: Measured on Columbia: the old rule dropped 3.4% of pairs
  (3.2% of border length), mostly LakePond. For borders touching a lake or
  reservoir, the median share actually in water was 19%, and 39% had under
  10% in water.
- 2026-10-10: Done, with Jack's choices: keep all borders and let the lake
  fill (over the lines) mask them; remove `--lake-threshold`; glaciers pale
  near-white and marshes/playas faint sage, both beneath the lines.
  `CACHE_VERSION` bumped to 2.

## [WSHED-26] `--line-threshold` help text names the wrong default

- **Status:** done
- **Priority:** unknown
- **Size:** quick
- **Depends on:** none
- **Tags:** cli, docs, bug
- **Commits:** 25fe430

The help for `--line-threshold` says the default is the 25th percentile; the
actual default comes from `--threshold-pct`, which defaults to 50. The project
memory notes the same stale "25th percentile".

### Notes
- 2026-11-28: Fixed in passing while replacing the width options for
  WSHED-21: the help now says it overrides `--threshold-pct`.

## [WSHED-27] Faster drawing: whole-line collections, drop the land union

- **Status:** done
- **Priority:** unknown
- **Size:** session
- **Depends on:** none
- **Tags:** rendering, performance
- **Related:** WSHED-3, WSHED-19
- **Commits:** 8af22bd

After WSHED-3 and WSHED-19, a cached Columbia render is 71 s, nearly all of it
drawing: boundary-line Chaikin smoothing 28 s, flowlines 14 s, land union
9 s, save 8 s, waterbodies 5–8 s.

- **Boundary lines and flowlines** build a Python list with one entry per
  segment. Each edge has a single width along its length, so whole smoothed
  polylines can go to `LineCollection` instead of per-segment pairs, and
  Chaikin can be vectorized with numpy over each coordinate array.
- **Land union** (`unary_union` of every catchment) is drawn in `bg_color`,
  the same colour as the axes background, so it likely has no visible effect
  and could be removed — confirm first.
- **Waterbodies** are added as one `PathPatch` per polygon; a single
  `PathCollection` (or one compound path) may be faster.

### Acceptance criteria
- [x] Cached Columbia render time drops substantially (target: under 30 s)
- [x] Output is visually unchanged; any pixel differences are explained

### Notes
- 2026-11-28: cached Columbia render 46 s → 6 s; drawing 42 s → 3 s (land
  union 6.3 → 0.3 via `coverage_union_all`, boundary lines 10.4 → 1.0,
  flowlines 7.5–17 → 0.3, open water 3.7 → 0.01, save 3.4 → 1.2). Much of
  the open-water cost was matplotlib's `add_patch` walking every vertex to
  update data limits; `add_artist` and `autolim=False` skip it.
- 2026-11-28: the land fill was invisible, as suspected, and is no longer
  drawn; the union is still needed for the clip path.
- 2026-11-28: before smoothing was fixed, the polyline change alone differed
  from the old output in ~11% of pixels by a shade (23 px by >10%), all at
  segment joints, where overlapping translucent segments used to darken.
- 2026-11-28: found that Chaikin never ran on boundary lines: the
  intersection returns 2-point segments only. Shared boundaries are now
  line-merged in `adjacency.py` (cache v3), so borders are really smoothed;
  Jack chose this (variant B) over keeping the unsmoothed look.

## [WSHED-28] Trace river distance through the national network

- **Status:** done
- **Priority:** P2
- **Size:** session
- **Depends on:** none
- **Tags:** algorithm, data
- **Related:** WSHED-1, WSHED-2, WSHED-3, WSHED-29
- **Commits:** 180dfba

`_enrich_tocomid` sets `tocomid = 0` for any reach whose downstream neighbour
was not downloaded, so a river leaving the fetch box becomes its own outlet.
On `data/columbia` the box edge cuts 164 such trees, holding 31,802 of the
network's reaches. Two tributaries that meet just outside the box therefore
get `river_dist = inf` and a full-weight divide between them.

The cached national VAA (`cache/nldplus_vaa.parquet`, 2.7M reaches) already
has `hydroseq`/`dnhydroseq` and `lengthkm` for every reach in CONUS. Extend
the network downstream through VAA alone, following `dnhydroseq` from each
cut reach until it reaches a true terminal, so every reach in the box traces
to its real outlet. The extra reaches are used only for distances, never
drawn, and need no geometry download.

Measured 2026-10-10: the 96 outlets inside the box are all NHDPlus terminals
(`dnhydroseq = 0`); none come from missing downloads. Those are a separate
question (see Notes).

### Acceptance criteria
- [x] Every reach's outlet is an NHDPlus terminal, not the fetch-box edge
- [x] River distances between reaches whose LCA lies outside the box are
  finite and use the real downstream path lengths
- [x] Cached adjacency is invalidated when this changes distances
- [x] `fetch` writes the reaches downstream of the box (comid, tocomid,
  lengthkm; no geometry) beside the GeoPackages, and adds them to an older
  data directory from the cached VAA
- [x] `render` needs nothing outside the data directory

### Notes
- 2026-10-15: Interior terminals are a separate issue. East of the Cascades
  many are plausible real sinks; in the Puget lowland they look like
  unmapped engineered connections. Example: two touching terminal trees
  south of Lake Washington, 23977880 (30 km², ends ~480 m from the Green
  River; fits Springbrook Creek / Black River pump station, unconfirmed) and
  23977830 (9 km², an ArtificialPath ending ~700 m from Big Soos Creek; fits
  Lake Meridian). NHDPlus non-network flowlines near both endpoints include
  no Pipeline or Underground Conduit. Sink handling is WSHED-29.
- 2026-11-28: The box edge also cuts the NHDPlus shoreline chain. Hood
  Canal runs along the box's west edge (−123.0 to −123.1), and the chain
  leaves the box and comes back, so each stretch inside it is its own tree:
  on Kitsap, outlets 24287186 (125 reaches), 24287280 (378), plus Dewatto
  River 24288056 and Deer Creek 23989301, whose downstream Coastline reaches
  were not downloaded. Their borders are the heavy Kitsap lines that stop at
  the shore in `--bbox -123.1129 47 -121 48 --threshold-pct 98`. Traced
  through the VAA, all five reach one terminal, 20324645, 4,800–5,500 km
  downstream along the coast: once this is fixed, distances between
  sea-draining rivers can run far along the shoreline (WSHED-30).
- 2026-11-28: Measured on `data/columbia`: the 164 cut outlets trace to 2
  terminals (163 to the Pacific shoreline terminal 20324645, 1 to Penn
  Cove), through 3,281 reaches (6,513 km) outside the box. Examples:
  Columbia – Willamette 173–827 km, Snohomish – Chehalis 2,007 km,
  Snohomish – Columbia 2,290–3,056 km, the last two along the shore.
- 2026-11-28: Decided with Jack, and promoted to ready then started: follow
  the shoreline chain faithfully, as inside the box (making shoreline
  distance cheaper is WSHED-30's call); trace at fetch time, so `render`
  stays offline; trace before attaching sinks, which attach only to drawn
  reaches. The auto threshold will shift up slightly.
- 2026-11-28: Implemented: `fetch` writes `downstream.csv` (and adds it to
  old directories); `build_network` appends its reaches after the drawn
  ones. `data/columbia`: every outlet is now an NHDPlus Coastline terminal
  (5 of them) and no edge is `inf`; `data/cincinnati` traces 36 cut rivers
  through 14,449 reaches down the Ohio and Mississippi. Cached adjacency
  needed no change, since distances are recomputed on load (WSHED-29).
  Side effect at high `--threshold-pct`: borders that were `inf` were
  always full width; now they compete in the percentile. On the PNW view
  (`--bbox -123.1129 47 -121 48 --threshold-pct 98`) the threshold rose
  from 124 to 298 km and the Cascade crest (~3,100–3,200 km) draws at about
  half width; the Snohomish – Green/Cedar divide (243 km, was `inf`) and the
  box-edge stubs disappear.
- 2026-11-28: Closed.

## [WSHED-29] Attach interior sinks to the network

- **Status:** done
- **Priority:** unknown
- **Size:** session
- **Depends on:** none
- **Tags:** algorithm, data
- **Related:** WSHED-22, WSHED-28, WSHED-34, WSHED-35
- **Commits:** c2492b4

Reaches that NHDPlus marks terminal (`dnhydroseq = 0`) inside the map start
their own watershed, so every border around them gets `river_dist = inf` and
a full-weight ring. On `data/columbia` there are 96 such trees (969 reaches):
71 east of the Cascade crest, 3 Puget Sound coastline networks, 8 on the
south flank of Mount Adams (e.g. Gotchen Creek, Lost Creek), and ~14 small
ones elsewhere, mostly in the Puget lowland.

Many are not real sinks. In the Puget lowland they look like unmapped
engineered connections: the two touching trees south of Lake Washington are
23977880 (30 km², ends ~480 m from the Green River; fits Springbrook Creek /
Black River pump station, unconfirmed) and 23977830 (9 km², ArtificialPath
ending ~700 m from Big Soos Creek; fits Lake Meridian). Non-network NHDPlus
flowlines near both endpoints contain no Pipeline or Underground Conduit.

**Proposed approach (Jack's):** attach each interior sink's terminal reach to
the nearest reach outside its tree, adding the straight-line gap to its
length. Small sinks near a river then read as ordinary tributary divides,
while a large basin keeps a visible outline, because catchments deep inside
it are far from the sink. No classification is needed for that.

**Experiment, 2026-10-15** (scratch copy of `data/columbia` with modified
`tocomid`/`lengthkm`; nothing committed):
- 91 sinks attached; gap median 1.18 km, 90th percentile 4.33 km, max 10.7 km.
- Skipped: Coastline terminals, and terminals ending within 200 m of a
  Coastline reach (they drain to the sea).
- Cycles avoided by following attachment chains; a sink may attach to
  another sink (23649466 → 24235258).
- Lake Washington crop: the touching pair and a small ring to the east became
  ordinary tributary-weight borders.
- East crop (`--bbox -120.0 45.55 -119.3 45.95`): the 392 km² sink 24235258
  (73 reaches, 5.1 km gap) kept a clearly visible, slightly lighter outline;
  small nearby sinks faded.
- Caveat: making ~900 infinite edges finite shifts the percentile-based auto
  threshold, so the whole map lightens slightly.

**Telling sink types apart.** Signals available:
- Terminal reach `ftype`: `Coastline` (sea outlet — never attach),
  `ArtificialPath` (ends in a waterbody, e.g. a lake with no mapped outlet),
  `CanalDitch`, `StreamRiver`; `fcode` distinguishes intermittent/perennial.
- `totdasqkm` (drainage area) from the cached VAA.
- Gap distance to the nearest outside reach.
- WBD HUC-12 `hutype` = `C` marks closed basins authoritatively. Verified
  2026-10-15 that `pynhd.WaterData("wbd12")` returns `hutype` (values seen
  near Puget Sound: S, F, W, I) and `noncontributingareasqkm`.
- NHDPlusV2 keeps its own sink records with a reason for each; unclear
  whether `pynhd` can reach them.

None of the Columbia sinks look like true large endorheic basins; the
biggest eastern ones (100–1,400 km²) look like intermittent streams that die
out before the Columbia. The region's large closed basins (Harney, Summer
Lake, Lake Abert) lie outside this box.

Suggested design: attach by default with the gap included; never attach
sea outlets; keep basins flagged closed by WBD (or above a drainage-area
cutoff if WBD is unavailable) as separate watersheds.

### Acceptance criteria
- [x] `fetch` stores each reach's NHDPlus terminal flag (`dnhydroseq = 0`),
  `ftype` and `totdasqkm` in `flowlines.gpkg`; re-running `fetch` on an
  older data directory adds them from the cached VAA without re-downloading
- [x] `render` attaches every interior sink's terminal reach to the nearest
  reach outside its own tree, adding the straight-line gap to its length
- [x] `Coastline` terminals are never attached; a terminal within 200 m of
  a `Coastline` reach is joined to that reach, not to an inland one
- [x] Attachments never form a cycle; a sink may attach to another sink
- [x] Rivers cut at the fetch-box edge are not treated as sinks (WSHED-28)
- [x] `--no-attach-sinks` restores the current behaviour
- [x] On a data directory without the new columns, `render` warns and draws
  without attaching
- [x] Lake Washington crop: the touching pair 23977880 / 23977830 renders
  at ordinary tributary weight

### Notes
- 2026-11-27: Decided with Jack: attach all sinks for now, with no
  closed-basin classification (a large basin keeps its outline anyway;
  WBD `hutype = C` is a follow-up once there is data with a real closed
  basin); attach by default, with `--no-attach-sinks` to turn it off.
  `data/columbia` has 2 roots with `terminalfl = 1` whose `dnhydroseq`
  points outside the box; they are treated as box-edge cuts, not sinks.
- 2026-11-27: Implemented. `data/columbia`: 91 attached (gap median
  1.19 km, max 10.68 km), 5 sea outlets left alone, matching the October
  experiment. The edge cache now stores geometry only in effect: distances
  are recomputed from the network on every load (0.3 s on Columbia), so
  toggling `--no-attach-sinks` needs no rebuild. That also covers
  WSHED-28's cache criterion.
- 2026-11-28: Jack found full-weight rings on Vashon and Harstine Islands
  (`--bbox -123.1129 47 -121 48 --threshold-pct 98`). Both were streams
  ending 0 m from a `Coastline` reach but not routed into its chain
  (23990385 north Vashon, 23990589 south Harstine), which the first version
  skipped as sea outlets, leaving them separate from the rest of the island.
  They are now joined to the nearest `Coastline` reach. In that view all
  remaining `inf` borders (570 edges, 651 km) are between trees cut at the
  fetch-box edge: WSHED-28, not WSHED-2.
- 2026-11-28: Closed. Closed-basin handling moved to WSHED-34 (spike:
  real examples and a simpler rule) and WSHED-35 (outside data).

## [WSHED-30] Spike: distance between watersheds that drain to the sea

- **Status:** done
- **Priority:** P4
- **Size:** session
- **Depends on:** none
- **Tags:** algorithm, exploration
- **Related:** WSHED-28, WSHED-29, WSHED-41, WSHED-47
- **Commits:** de2d780

How should river distance be measured between two adjacent watersheds that
reach the sea separately? Current behaviour is acceptable for most purposes;
this is to decide whether to change it.

**Current behaviour (found 2026-10-16).** NHDPlus `Coastline` flowlines trace
the shore and are chained with a flow direction to a terminal; rivers
entering the sea join the chain. The LCA computation simply follows it:
- Same chain: distance = each river to its mouth + shoreline between the
  mouths. The Green, Cedar, Puyallup, Nisqually and Miller Creek share one
  2,513-reach tree whose chain ends at Eld Inlet (just outside the Columbia
  box). Shoreline distance can far exceed the distance across water: rivers
  on opposite sides of an inlet are measured all the way round it.
- Different chains: `inf`. Chico and Curley Creeks (Kitsap) drain to a
  separate 378-reach chain, so their borders with east-side rivers are
  full weight.

On `data/columbia`, 3.3% of edges (3.9% of border length) are `inf`, mostly
from the box edge (WSHED-28) and sinks (WSHED-29); sea-outlet pairs are a
small share today. After WSHED-28, nearly all remaining `inf` borders will
be between separately sea-draining watersheds, including Puget Sound vs the
Columbia (Pacific at Astoria), so this becomes more visible.

**Options to evaluate:**
1. **Keep the shoreline chains, but make shoreline distance cheaper** (Jack's
   suggestion). Shoreline length is scale-dependent: for a coast of fractal
   dimension D, length L measured at resolution ε relates to span R roughly
   as L ≈ ε (R/ε)^D, so an effective span R ≈ ε (L/ε)^(1/D) discounts
   convoluted shoreline. D ≈ 1.2–1.3 is typical for rugged coasts; ε would be
   the NHD mapping resolution. Separate chains would still be `inf` unless
   joined (see 2 or 3).
2. **One shared sea endpoint**: distance = sum of each river's length to the
   sea. Simple; under-weights short creeks on opposite sides of a narrow
   ridge that drain to different seas.
3. **Sea endpoint plus the gap between mouths**: option 2 plus straight-line
   (or over-water) distance between the two mouths. Independent of how
   NHDPlus routes the coastline chains.
4. **Add the missing water links** (raised 2026-11-29). In a tree the
   shortest two-way path is the LCA path, so making reaches two-way changes
   nothing by itself; what matters is adding the connections the tree
   leaves out (chain ends that touch, minor divergences) and taking the
   shortest path through them. Unlike 2 and 3 it uses only real water, so
   watersheds either side of an isthmus or narrow island stay far apart.
   Shares its mechanism with WSHED-41.

Jack's view (2026-11-29): options 2 and 3 would show watersheds on either
side of an isthmus or narrow island as close when they are very different;
use them only if nothing else works.

Output: a recommendation, with comparison renders of Puget Sound (e.g.
`--bbox -122.65 47.30 -122.0 47.75`), and a follow-up implementation item.
Easiest to evaluate after WSHED-28, though not blocked by it.

### Notes
- 2026-11-28: Correction to "Different chains" above. Chico and Curley
  Creeks' 378-reach chain (outlet 24287280) is not separate in NHDPlus: it
  is the same shoreline chain, cut where Hood Canal crosses the fetch box's
  west edge (see WSHED-28's notes). Traced through the VAA, every Kitsap
  outlet reaches one terminal, 20324645, roughly 5,000 km down the coast, so
  NHDPlus may chain the whole Pacific shoreline. After WSHED-28 the
  shoreline distances in option 1 could be very large.
- 2026-11-29: two test cases from the state maps, raised by Jack. (1) New
  York, the Harlem River vs the East River across Randalls Island
  (`data/new-york`, around -73.93, 40.80): borders of about 1,400 km
  between catchments a few hundred metres apart. This turned out to be a
  divergence, not a coastline problem; details in WSHED-41. (2) Washington,
  the San Juan Islands near Orcas (`render data/washington --bbox -123.2
  48.4 -122.6 48.8`): every island's shore has its own `Coastline` chains,
  none joined to the mainland's. Orcas's shore is two arcs: 23953897 ...
  23953891 (7 reaches, 61 km) from the west end (-123.001, 48.619) along
  the south side through West Sound and East Sound to near Obstruction Pass
  (-122.829, 48.616), and 23953893, 23953895 (2 reaches, 57 km) from there
  along the north shore back to the start. The arcs touch at both ends but
  each ends at its own terminal (`tocomid = 0`), so borders between them are
  `inf`. Joining one end alone would only move the problem: the ring would
  become one chain, and creeks either side of its single terminal would
  measure the whole loop (~118 km). Under option 4 one join becomes a tree
  edge and the other a missing link. Washington has 831 `Coastline` reaches
  and 11 coastline terminals; New York 1,717 and 1.
- 2026-12-16: WSHED-41 (1ceae6e) adds two-way links where one shoreline
  chain's end touches another's start, which makes the Orcas island borders
  finite. What remains here is narrower: the chains are still one-way, so
  two bays on the same chain are measured along it in one direction only
  (Flushing Bay vs Jamaica Bay in Queens goes round Long Island). Proposal:
  make Coastline (and perhaps tidal/estuary) reaches two-way, so distance
  along the shore takes the shorter direction. Options 2 and 3 stay out
  (isthmus objection).
- 2026-12-17: Plan for the next session, discussed with Jack. **Metric:**
  distance = the smaller of (1) today's river distance (both routes going
  only downstream, either branch at a fork) and (2) A's route to where it
  first reaches the sea + B's likewise + the shortest path between those
  two points through the sea network, which is two-way. The sea path runs
  along reaches NHDPlus draws through the water (shoreline chains, centre
  lines through bays), never across land, so the isthmus objection holds.
  **Method:** shortest paths over the sea reaches once per render (a few
  thousand reaches per region, so seconds at most), not chains of links;
  the one-link rule cannot go backwards along a shore. **Decision for
  Jack: what counts as sea.** `Coastline` reaches alone make each chain
  two-way, but do not fix Queens: Flushing Bay first meets a `Coastline`
  reach at Throgs Neck, and the shortest way from there to Jamaica Bay along
  the shore is still round Long Island. Adding tidal straits and bays
  (likely test: reaches inside the sea and bay polygons in `areas.gpkg`;
  East River, Harlem River, Upper Bay) fixes Queens and covers Hell Gate
  without the fork link. Making a single channel two-way changes nothing
  (the distance between two mouths is the same either way), so the tidal
  Hudson is harmless. The risk is anything wrongly counted as sea that joins
  two basins, such as a locked canal. Sea-level canals with no locks (Cape
  Cod) are sea, consistent with Jack's lock logic. Check with the cases in
  `TEST_CASES.md`.
- 2026-12-17: Jack decided what counts as sea: `Coastline` reaches plus the
  ArtificialPaths through any area polygon that touches a `SeaOcean` or
  `BayInlet` polygon (one hop; chaining touching polygons climbs the Hudson
  to the Mohawk). NHDPlus's VAA has no tidal flag, and the sea polygons alone
  miss the East River. In New York this adds 892 reaches (863 km), including
  the lower Connecticut whole, since NHDPlus draws it as one polygon. Making a
  single channel two-way changes nothing. Implemented as WSHED-47. Closed.

## [WSHED-31] Remove files left from the raster pipeline

- **Status:** done
- **Priority:** unknown
- **Size:** quick
- **Depends on:** none
- **Tags:** cleanup
- **Commits:** 231ff05

`terrain.txt`, `sample.txt` and `sample.png` are inputs and output of the
raster pipeline dropped in August (see the archive); nothing in the code reads
them now. `terrain.txt` also has an uncommitted local change. Found by repo-docs
(2026-10-31). `SPEC.md` still specifies that pipeline (`watershed-mapper
generate`, `render INPUT.txt`, terrain files), so decide whether it goes too,
is archived, or is rewritten for the vector tool; check `STORIES.md` likewise.

### Acceptance criteria
- [x] The three files are gone and nothing refers to them
- [x] `SPEC.md` no longer describes commands the tool does not have

### Notes
- 2026-11-28: `terrain.txt` removed at Jack's request (its uncommitted
  local change discarded with it). `sample.txt`, `sample.png` and `SPEC.md`
  remain.
- 2026-12-17: Done, Jack's choice: `sample.txt`, `sample.png`, `SPEC.md`
  and `STORIES.md` deleted (git history keeps them). `SPEC.md` described only
  the raster tool, which the README's How it works replaces; every story in
  `STORIES.md` already had a backlog item. Nothing refers to them.

## [WSHED-32] No tests

- **Status:** done
- **Priority:** unknown
- **Size:** session
- **Depends on:** none
- **Tags:** test
- **Commits:** cd0bc18

There are no tests. The pure parts are the obvious start and need no network
or data: river distance and the LCA table on a small hand-built network
(`build_lca_table`, `river_distance`, including the infinite distance between
watersheds), the line-width mapping in both modes (`_line_widths`,
`_auto_params`), Chaikin smoothing, and the adjacency cache key changing when
the data does (`cache_key`). Add `pytest` as a dev dependency in
`pyproject.toml`. Found by repo-docs (2026-10-31).

### Acceptance criteria
- [x] `pytest` runs offline and covers river distance, line widths and the cache key
- [x] The README's `### Test` gives the command

### Notes
- 2026-12-17: Done. `tests/test_network.py` (LCA; tree distances and `inf`
  across watersheds; forks: either branch from above, a divide below; the
  sea: a small Hell Gate where the two-way strait beats the long way round,
  and an area away from the sea that does not count) and
  `tests/test_render_and_cache.py` (line widths and `_auto_params`, Chaikin
  open and closed, `cache_key`). 22 tests, 1.5 s, offline. `pytest` is the
  `dev` extra: `pip install -e '.[dev]'`.

## [WSHED-33] Keep rendered PNGs in an ignored directory

- **Status:** done
- **Priority:** unknown
- **Size:** quick
- **Depends on:** none
- **Tags:** cli, output
- **Commits:** e8dc819

Renders pile up beside the code (`temp*.png`, `cincinnati.png`), and
`render` writes `map.png` there by default, which is also the README's
committed example image, so every default render modifies a tracked file. Give
renders a directory of their own that is ignored (`renders/`, say), make it the
default for `--output`, and move the README's example image somewhere that
default does not overwrite. Raised by Jack during repo-docs (2026-10-31).

### Acceptance criteria
- [x] A default `render` writes into an ignored directory and changes no tracked file
- [x] The README example image is not overwritten by a default render

### Notes
- 2026-11-29: untracked renders in the repo root now: `cincinnati.png`,
  `pnw.png`–`pnw5.png`, `puget.png`, `puget-lin.png`, `puget-log.png`,
  `rainier.png`, `wa.png` (the `temp*.png` files are already ignored).
- 2026-12-17: Done, Jack's choices: `render --output` defaults to
  `renders/map.png`, `renders/` is ignored and render creates missing
  folders; the README image moved to `docs/example.png`; the 15 untracked
  root renders moved into `renders/`. README examples write there too. The
  ignored `temp*.png` files stay in the root.

## [WSHED-34] Spike: which real sinks to show, and a simpler attachment rule

- **Status:** question
- **Priority:** P4
- **Size:** session
- **Depends on:** none
- **Tags:** algorithm, data, exploration
- **Related:** WSHED-29, WSHED-35, WSHED-40

WSHED-29 attaches every interior sink to the nearest outside reach. Before
pulling in other data to tell real closed basins apart (WSHED-35), find the
sinks that should actually show as their own watersheds, and see how they
look now.

**What to do:**
- Find examples of real sinks worth showing: candidates are Harney Basin,
  Summer Lake and Lake Abert in Oregon (outside the `data/columbia` box), and
  closed basins elsewhere in the Great Basin. Fetch a few small regions.
- Render each with the current rule and with `--no-attach-sinks`.
- Try Jack's simpler rule: **only attach a sink if there's a region that
  doesn't flow into it**. Meaning (confirmed by Jack, 2026-11-28): attach a sink
  only where it ends at the edge of its own drainage, next to land that
  drains elsewhere (a stream that dies out near a river, an unmapped pump
  station). A sink whose end is surrounded on all sides by its own drainage
  (a lake in the middle of a closed basin) stays a separate watershed. Render
  the examples, and the `data/columbia` sinks, under that rule too.

Output: a recommendation (keep attach-all, adopt the simpler rule, or go
on to WSHED-35), with comparison renders, and revisions to WSHED-35.

### Notes
- 2026-11-29: a real closed-basin test case inside Washington: the Grand
  Coulee and Channeled Scablands around Banks Lake (`data/washington`,
  `render --bbox -119.75 47.2 -118.6 48.1`), with about 21 attached sinks in
  that view. The Lower Grand Coulee lakes (sink 23096902, 44 reaches, near
  Lake Lenore) are attached to Rattlesnake Creek 3.7 km to the west, across
  a ridge, instead of the Crab Creek side, leaving a heavy border that ends
  where the sink's tree does. NHDPlus's own `totdasqkm` for that reach is
  192,787 km², roughly the Columbia above Grand Coulee, so its accumulation
  routes the river through Banks Lake into the Lower Coulee, contrary to the
  `tocomid` topology. Soap Lake's basin is a no-flowline catchment (-81506),
  which WSHED-40 currently drops.

## [WSHED-35] Use outside data to tell real closed basins from false sinks

- **Status:** idea
- **Priority:** P4
- **Size:** session
- **Depends on:** WSHED-34
- **Tags:** algorithm, data, fetch
- **Related:** WSHED-29

Keep basins that an authoritative source marks closed as separate
watersheds, instead of attaching them (WSHED-29). Sources, from WSHED-29's
"Telling sink types apart":
- WBD HUC-12 `hutype = C` marks closed basins. Verified 2026-10-15 that
  `pynhd.WaterData("wbd12")` returns `hutype` (values seen near Puget Sound:
  S, F, W, I) and `noncontributingareasqkm`. It would add a download to
  `fetch`.
- NHDPlusV2 keeps its own sink records with a reason for each; unclear
  whether `pynhd` can reach them.

Deferred from WSHED-29 (2026-11-27) because `data/columbia` has no real
closed basin to test against; WSHED-34 finds some first.

## [WSHED-36] Water and flowlines drawn past the edge of the data

- **Status:** done
- **Priority:** unknown
- **Size:** quick
- **Depends on:** none
- **Tags:** rendering, bug
- **Commits:** 51c2251

NHDPlus returns water polygons and flowlines whole, so wide rivers, Puget
Sound and lakes crossing the fetch box ran past the edge of the map (the
Columbia at the east edge, the Ohio off the bottom of `data/cincinnati`).
Raised by Jack, 2026-11-28.

Fixed by clipping water fills, ice and marsh tints and flowlines to the land
(catchment union) plus the fetch box. Clipping to the land alone would drop
open water between catchments such as Puget Sound. The fetch box is not
stored, so `render` recovers it from the catchments: a bbox fetch keeps every
catchment touching the box, so the west edge is the least eastern extent of
any catchment, and so on. Exact for `data/columbia` (−123, 45, −119, 48) and
`data/cincinnati`, within 0.01° for a tiny Rainier box. For a HUC fetch it is
only a box around the HUC, so water just outside an irregular HUC boundary
can still show.

### Acceptance criteria
- [x] No water or flowline is drawn outside the land plus the fetch box
- [x] Open water inside the box between catchments (Puget Sound) is kept

## [WSHED-37] Adjacency cache key ignores the code that shapes the edge set

- **Status:** idea
- **Priority:** unknown
- **Size:** quick
- **Depends on:** none
- **Tags:** data, bug
- **Related:** WSHED-3

The edge cache (`adjacency.cache_key`) hashes only `flowlines.gpkg`,
`catchments.gpkg` and `CACHE_VERSION`. Which catchments become edges also
depends on code: `build_adjacency` keeps only catchments in the network
(`comid_to_idx`), and `build_network` has changed since (WSHED-28, WSHED-29).
Nothing bumped the version, so an old cache kept serving a stale edge set.
Found 2026-11-28 during WSHED-27: the v2 Columbia cache had 96,324 edges, a
fresh build 96,659. Raised with Jack, who asked for this item.

Options: hash the source of `adjacency.py` and `network.py` into the key
(rebuilds on any edit, even a comment), or store the set of network comids
the cache was built from and rebuild when it differs (exact, tied to the
data rather than the code).

### Acceptance criteria
- [ ] A change to which catchments are in the network invalidates the cache
- [ ] An unchanged rerun still reuses the cache

## [WSHED-38] Default the render view to the fetch box, not the catchments' extent

- **Status:** idea
- **Priority:** unknown
- **Size:** quick
- **Depends on:** none
- **Tags:** rendering, cli
- **Related:** WSHED-24, WSHED-36, WSHED-43

Without `--bbox`, `render` sizes the view and centres the projection on the
catchments' bounds. A bbox fetch keeps every catchment touching the box,
whole, so one huge catchment can stretch those bounds far past the box.
NHDPlus covers Canada with a few such catchments and no flowlines (the
upper Columbia in BC is one catchment of 54,881 km²), so on `data/washington`
(`fetch --bbox -124.9 45.5 -116.9 49.0`, 2026-11-29) the view runs to
52.9°N, the projection is centred on southern BC, and the state fills the
bottom half of the image. `render --bbox -124.9 45.5 -116.9 49.0` works
around it.

The default view (and the default projection centre) should be the fetch
box. `render.fetch_box()` already recovers it from the catchments for the
water clip; storing the box at fetch time instead would make it exact for
HUC fetches too and would also let `fetch` skip the region argument when
the data is cached (a loose end from WSHED-28/29).

### Acceptance criteria
- [ ] On `data/washington`, `render` with no `--bbox` frames the fetch box
- [ ] `--bbox` still overrides the view
- [ ] Data fetched before the change still renders, with the box recovered
  from the catchments as now

## [WSHED-39] Scale line widths with the output size

- **Status:** idea
- **Priority:** unknown
- **Size:** session
- **Depends on:** none
- **Tags:** rendering

Line widths (`--line-max-width`, default 3 pt, and `--flowline-width`) are
in points at a fixed 100 dpi, so they stay the same number of pixels
whatever `--width`/`--height` is. On the Washington map at 4800×3120
(2026-11-29) the main divides are about 4 px wide and read as faint over
the whole image, though detail is good when zoomed in. Scaling widths
with the image (for instance with its diagonal relative to 1600×1200), or
a single `--scale` factor, would let a large render look like a bigger
copy of a small one. How far widths should grow is a visual choice: show
Jack labelled variants.

### Acceptance criteria
- [ ] A large render can be made to look like an enlarged default-size one
  without hand-tuning each width option
- [ ] Default-size renders are unchanged

## [WSHED-40] Catchments with no flowline are dropped, cutting heavy borders short

- **Status:** active
- **Priority:** unknown
- **Size:** multi
- **Depends on:** none
- **Tags:** algorithm, bug
- **Related:** WSHED-29, WSHED-34
- **Commits:** 25332e6, b77eb0e

`build_adjacency` keeps only catchments whose featureid is a reach in the
network. NHDPlus also has catchments with a negative featureid and no
flowline: land that drains nowhere, such as closed depressions. These are
dropped entirely, so none of their borders is drawn: a heavy border between
two network catchments stops dead where it reaches one, and the catchment's
own outline is missing.

Found 2026-11-29 on `data/washington` around Banks Lake (`render --bbox
-119.75 47.2 -118.6 48.1`), raised by Jack. With `--no-attach-sinks`, 9 of the
11 places where a heavy line stops abruptly in that view are at such a
catchment, among them a large one west of Banks Lake (-81690) and Soap
Lake's basin (-81506). Washington has 186 of them (0.3% of catchments),
mostly in the dry interior.

Options: include them as trees of their own (their borders `inf`, drawn at
full weight, as other closed basins are with `--no-attach-sinks`), or attach
each to a neighbour as WSHED-29 attaches sinks; the second is the same
question WSHED-34 asks about closed basins.

**Chosen rule (2026-12-21, Jack): fill and spill.** A no-flowline catchment
(an *orphan*) is treated as a depression that, if it filled, would overflow
into its lowest neighbour. Orphans are attached by priority-flood (Barnes et
al. 2014) over the catchment adjacency graph:

- A queue holds attached catchments keyed by elevation, lowest first; it
  starts with every network catchment, at its reach's smoothed minimum
  elevation (`MINELEVSMO` from `elevslope.dbf` in each VPU's
  NHDPlusAttributes archive, 23 MB for VPU 17).
- Pop the lowest; attach each unattached orphan next to it, and push the
  orphan at its parent's elevation (the level at which it spills). Ties go
  to the neighbour with the longest shared boundary. Neighbours meeting
  only at a corner are not ways out. Coastline reaches, which NHDPlus gives
  no elevation, are at 0 m.
- An orphan becomes a virtual reach in the tree, a child of its parent's
  reach, with length the straight-line gap from its centroid to the parent
  reach (to the parent's centroid if that is an orphan), as sinks are
  charged (WSHED-29). The distance
  code then needs no special case, and borders between orphans get real
  weights.
- Orphan groups that touch no network catchment stay closed basins, drawn
  at full weight.

Recursion falls out of the queue: an orphan surrounded by orphans is
attached once one of them is. Any attachment closes the heavy lines; the
rule decides which way round an orphan the divide runs, which matters for
large groups (the Snake River Plain: 1,161 orphans, 28,000 km² in
`data/pnw`). Closed basins with sinks (WSHED-34) could later go through the
same pass.

### Acceptance criteria
- [x] Borders of no-flowline catchments are drawn
- [x] Their weight follows a stated rule, chosen with Jack (fill and spill, above)
- [x] `fetch` writes reach elevations; data fetched before this still renders (orphans then attach by longest shared boundary alone)
- [x] An orphan surrounded only by orphans is attached; one with no network neighbour stays a closed basin
- [x] Tests cover spill to the lower neighbour, recursion and the tie-break
- [ ] Banks Lake (`data/washington`) and the Snake River Plain (`data/pnw`) shown to Jack before and after

### Notes

- 2026-12-21: Jack chose fill and spill with virtual reaches and longest shared boundary as tie-break; started.
- 2026-12-21: Implemented: `orphans.py`, `elevation.csv` from
  each VPU's `elevslope.dbf` (`fetch` adds it to old directories), adjacency
  over every catchment (cache v4, built before the network),
  `--no-attach-orphans`, 5 tests. `data/washington`: 186 orphans, 1,732 km².
  `data/pnw`: 1,033 orphans, 23,512 km², 718 decided by elevation; attaching
  takes 6 s. Before/after views in `renders/wshed40/`.
- 2026-12-21: Open: on the Snake River Plain the Big Lost / Little Lost /
  Birch Creek sinks (5,157 km² ending at 23241390, 1,455 m) found no reach
  within 50 km, because the plain around them is orphans, so they stay a
  closed basin and their border across the plain is now drawn at full
  weight. Letting a sink attach through attached orphans would join them to
  the Snake; that is the WSHED-34 question.

## [WSHED-41] River distance across divergences (split rivers and canals)

- **Status:** done
- **Priority:** unknown
- **Size:** session
- **Depends on:** none
- **Tags:** algorithm
- **Related:** WSHED-30, WSHED-34, WSHED-40
- **Commits:** 1ceae6e

The network gives each reach one downstream, NHDPlus's main path, so where
water splits the minor branch (`divergence = 2`) has nothing flowing into
it. Catchments on the two branches meet only far downstream, even though a
drawn flowline joins them, and their border is heavy.

Found 2026-11-29 below Banks Lake, raised by Jack: the water divides at the
Main Canal; the main branch continues as canal reach 23095888, while the
minor branch, connector 24964139, is drawn crossing a 324 km border between
its own catchment and 23095888's. Canals themselves are followed as
drainage when they are the main path.

A strict tree cannot express a split. One approach: measure distance both
through the tree and through each split point (from one catchment up to the
split and down the other branch), and take the shorter. How common
divergences are, and how often they put a flowline across a heavy border,
is not yet measured.

### Notes
- 2026-11-29: Hell Gate is the same case (found under WSHED-30). The
  Harlem River (26408394) runs through Hell Gate (26408398) into node
  200090053, where the main path goes south down the lower East River
  (26408400, `divergence = 1`) to the Battery and the harbour's coastline
  chain, and a minor branch (26408402, `divergence = 2`; then 26431905,
  6242077) goes east by the Bronx Kills to Throgs Neck. The chain runs one
  way, from the Battery along Long Island's south shore, round Montauk, back
  along the north shore to Throgs Neck, then up the Connecticut shore to a
  terminal near Watch Hill, RI (6141268, -71.764, 41.329). Catchments on the
  two branches first meet at Throgs Neck, so the Harlem side measures 875
  reaches (1,393 km) round Long Island against 14 km for the east side; the
  real link is a few kilometres through Hell Gate. View: `render
  data/new-york --bbox -74.05 40.7 -73.8 40.9`. Below Banks Lake, too, the
  canal 23095888 (main) and the connector 24964139 (minor) both leave node
  50018864.
- 2026-11-29: Measured: minor-divergence reaches number 339 in
  `data/washington` (65,072 reaches) and 2,296 in `data/new-york`
  (112,033). By ftype, Washington: StreamRiver 273, ArtificialPath 64,
  CanalDitch 1, Connector 1; New York: StreamRiver 2,002, ArtificialPath 280,
  CanalDitch 9, Pipeline 3, Connector 2. An exact shortest path over tree
  plus missing links would be minutes on New York; the single-detour rule
  above costs a few extra LCA lookups per border (forks on each side's
  downstream path), probably seconds, to be measured. Paths that need two
  missing links in a row would be missed; count how often. Fetch would
  need to keep `fromnode`, `tonode` and `divergence` from the cached VAA.
  This fixes the Banks Lake canal border only; the Lower Grand Coulee
  attachment (WSHED-34) and Soap Lake (WSHED-40) are separate.
- 2026-11-29: Which canals count, raised by Jack: the Lake Washington Ship
  Canal should be drainage; canals like the Erie (or Panama) should not.
  NHDPlus has no such class. The Ship Canal is not `CanalDitch`: it is
  `ArtificialPath` (fcode 55800) and `StreamRiver` reaches, the main path
  out of Lake Washington (24537870 ... 24537862, ~1,480-1,550 km²), so it is
  drainage today and under any divergence rule. The Erie Canal in
  `data/new-york` mixes `CanalDitch` and `ArtificialPath`; from Rochester
  east to Lyons it is a main path collecting local creeks (e.g. Red Creek),
  and its links between basins are minor divergences: the Lockport to
  Rochester section (904130059, `CanalDitch`, 96 km) and a branch of the
  Genesee at Rochester into the canal (904130054, `ArtificialPath`). So
  ftype of the minor reach alone does not identify a canal link.
- 2026-11-29: Prototype (scratchpad `links2.py`, wrapping `build_network`
  and `river_distance`; package unchanged). Links: each minor branch to the
  reach(es) entering its fork node, plus coastline terminals whose end
  touches another coastline reach's start (11 in Washington: the island
  rings). Canal rule, Jack's choice: skip a minor branch whose route, down
  to where it meets other water, includes a `CanalDitch` or `Pipeline` reach
  (skips 5 in Washington, including the Columbia's branch into the Banks
  Lake feeder canal, 23034236; 18 in New York, including the Genesee into
  the Erie Canal and the Lockport section). Distance = min(tree, one detour
  through one link); each link is registered on its ends and on the
  reaches up to 20 km downstream of them, and only links within 100 km of
  a reach's own path are tried. Registering on the ends alone (a first
  version) fixed Hell Gate but left a heavy Flushing Bay vs Jamaica Bay
  line in Queens, whose route goes up the branch to the fork.
- 2026-11-29: Results, rendered at each view's current width scale (the
  auto threshold and top are per view, so removing a view's heaviest lines
  otherwise rescales the rest). Hell Gate: gone, and so is the Queens line.
  Orcas: the island borders drop from `inf` to medium. Rochester: same as
  today under the canal rule; following every fork erases the Genesee
  divides. Banks Lake: the canal rule removes the heavy lines along the
  Lower Grand Coulee; every fork also joins Banks Lake to the Columbia.
  New York overall: 141 borders shorten by over 1,000 km and 389 by
  100-1,000 km; 95 `inf` become finite. The biggest clusters are real
  improvements: Westchester's Hudson vs Long Island Sound divide and western
  Long Island's north vs south shore, both now measured by water through
  Hell Gate instead of round Long Island. 35,000 borders change by under
  10 km (braids). Open problem: Steele Creek near Ilion (8085911, a
  perennial-stream minor branch from the Mohawk side to the Susquehanna)
  erases about 100 km of the Mohawk-Susquehanna divide (3,863 km today) in
  `--bbox -75.4 42.75 -74.85 43.1`. Speed: the prototype takes 140-170 s for
  New York's distances and 25 s for Washington's, against 2 s and 1 s
  today; the first version took 5.6 s. Pure Python; an implementation would
  need numba or vectorizing.
- 2026-11-29: Jack chose to ignore small forks (option 2 of three: accept,
  drainage cutoff, fixed cost per link). Drainage at a fork = sum of
  `totdasqkm` of the reaches entering its node: Hell Gate 34,566 km²,
  Steele Creek 7.1, Banks Lake connector 192,514, Genesee into the Erie
  Canal 7,410. Forks below 25 km² are dropped (70 of 339 in Washington, 667 of
  2,296 in New York; 10/50/100 km² would drop 43/87/116 and 444/853/1,058).
  Steele Creek's divide is restored; the other views are unchanged.
- 2026-11-29: Performance (scratchpad `links3.py`). (1) Tree distances
  for all borders at once, binary lifting vectorized over pairs in numpy:
  New York 2.0 s -> 0.2 s, identical results. (2) Exact pruning: a detour
  through a link (a, b, w) can shorten any distance by at most
  tree(a, b) - w, so links whose shortcut is under 5 km are dropped (1,517
  of the remaining New York links, mostly braids); no distance moves by
  more than 5 km from the exact one-detour answer, and the affected borders
  keep today's distance. (3) Candidate detours are collected by a pruned
  walk and evaluated in one vectorized batch. Result: distances 1.9-2.0 s
  for New York and 0.9-1.0 s for Washington, as fast as today, with no new
  dependency. Building the links takes another 2-3.5 s, mostly reading the
  national VAA parquet; storing `fromnode`, `tonode`, `divergence` and fork
  drainage at fetch time would remove that. Settings: forks >= 25 km²,
  shortcut >= 5 km, links registered 20 km downstream of their ends,
  detours tried within 100 km of a reach's path.
- 2026-11-29: Jack's lock logic: a canal stretch whose locks step down one
  way is ordinary drainage; a summit level, with locks down both ways,
  should be a divide. That is a strict downstream definition: distance = the
  shortest pair of routes, each going only downstream, to where they meet,
  taking either branch at a fork. Prototype (`links4.py`, mode `dag`): fork
  links one way (from the reaches entering the fork onto the minor branch),
  registered on their own reach only, coast links both ways, no canal rule,
  no drainage cutoff. Rochester: the Red Creek ring's Genesee side goes
  (Genesee water reaches the canal through the fork); three small rings
  east of it stay, and are right by the rule (Erie Canal locks 32 and 33
  step down eastbound, so the canal really carries those creeks east to the
  Oswego). Steele Creek: the divide survives except a few km at the fork.
  Hell Gate: the Harlem/Bronx line goes, but the Queens Flushing Bay vs
  Jamaica Bay line returns: that needs the sea two-way (WSHED-30). Rome
  summit: NHDPlus does not join the Mohawk to Wood Creek, so it is already
  a divide.
- 2026-12-16: Jack chose the strict rule; done in 1ceae6e. `fetch` writes
  `forks.csv` (minor branch, inflowing reach) from the cached VAA, and adds
  it to older directories when re-run. Fork links cost the inflowing reach's
  length (the prototype used the branch's). Links saving under 5 km dropped:
  196 fork and 0 coast links kept on New York, 85 and 10 on Washington.
  Distances vectorized: 0.25 s for New York (325,019 borders), 0.16 s for
  Washington, against about 2 s and 1 s before. Checked against brute force
  on 2,000 borders. New York: 3,670 borders shortened, 14 `inf` made
  finite. The three Rochester rings and the east side of Red Creek's basin
  remain; whether canal catchments should be drawn that way is a display
  question, not routing.

## [WSHED-42] `fetch` should not need a region when the data is cached

- **Status:** idea
- **Priority:** unknown
- **Size:** quick
- **Depends on:** none
- **Tags:** fetch, cli
- **Related:** WSHED-43

Re-running `fetch` on an older data directory adds what is missing
(`areas.gpkg`, `downstream.csv`, the sink columns) from what is already
there, and ignores the region. The CLI still requires `--huc` or `--bbox`,
so upgrading meant passing a dummy one (`fetch --bbox 0 0 1 1 --output
data/X`, used on `data/columbia` and `data/cincinnati` for WSHED-28/29).
Noted 2026-11-28, added to the backlog 2026-11-29 at Jack's request.

The region could be optional when the core GeoPackages exist. `areas.gpkg`
is still fetched by region when missing, so a cached directory without it
needs the region from somewhere: the stored region of WSHED-43, or an error
asking for one.

### Acceptance criteria
- [ ] `fetch --output DIR` on a fully fetched directory upgrades it with no
  region argument
- [ ] With nothing cached, `fetch` still requires `--huc` or `--bbox`

## [WSHED-43] Store the fetch region with the data

- **Status:** idea
- **Priority:** unknown
- **Size:** quick
- **Depends on:** none
- **Tags:** fetch, data
- **Related:** WSHED-36, WSHED-38, WSHED-42

The region a directory was fetched with is not saved. `render.fetch_box()`
recovers a box from the catchments for the water clip (WSHED-36): exact for
a bbox fetch on the data tried, but only a bounding box around the HUC for a
HUC fetch, so water just outside an irregular HUC can still show. Writing
the region (the bbox, or the HUC code and its polygon) beside the
GeoPackages would make the clip exact for HUC fetches, give WSHED-38 its
default view directly, and let WSHED-42 re-fetch a missing layer without a
region argument. Data fetched before the change keeps the recovered box.
Noted 2026-11-28, added to the backlog 2026-11-29 at Jack's request.

### Acceptance criteria
- [ ] `fetch` writes the region it was given into the data directory
- [ ] `render` uses the stored region when present and recovers the box as
  now when it is not

## [WSHED-44] Basins that leave the US separately are never joined

- **Status:** idea
- **Priority:** unknown
- **Size:** unknown
- **Depends on:** none
- **Tags:** algorithm, data
- **Related:** WSHED-28, WSHED-30, WSHED-35

NHDPlus stops at the Canadian border, so river systems that join in Canada
end at separate terminals, and every border between them is `inf` (full
weight). Found 2026-11-29 on `data/new-york` (`fetch --bbox -79.8 40.45
-71.8 45.05`; 0.66% of edges `inf`, against 0.1% in Washington). Six trees:
the Atlantic tree (83k reaches, which also holds the Allegheny through the
Gulf coast chain), Lake Ontario (16k), the Adirondack St. Lawrence
tributaries (7k), Lake Champlain (3.6k), Lake Erie (1.9k) and a 33-reach
tree at the Vermont–Quebec corner. Heaviest `inf` stretches: Lake Ontario
vs Atlantic, 832 edges across the middle of the state; Champlain vs
Atlantic, 446; Ontario vs the St. Lawrence tributaries, 315.

All of these reach the sea through the St. Lawrence. Ontario vs Atlantic
is a major divide anyway, but Lake Erie vs Lake Ontario and Champlain vs
the St. Lawrence tributaries should be modest. Options: a known join for
each border terminal (Niagara River to Lake Ontario, the St. Lawrence and
Richelieu downstream), entered by hand or from Canadian data; or the shared
sea endpoint of WSHED-30's option 2. The same issue will apply on the
Columbia, Kootenai and Okanogan in Washington wherever the data's tree is
cut at the border.

Related scale issue on the same data: the Allegheny–Susquehanna divide
measures about 16,000 km, through the Mississippi, the Gulf and the
Atlantic coast chain, so the 99.9th percentile (TOP_PCT) is 15,758 km and
the 99th-percentile border gets about 39% of full width (56% in Washington).

## [WSHED-45] Spike: how far does NHDPlus HR reach into Canada?

- **Status:** question
- **Priority:** unknown
- **Size:** session
- **Depends on:** none
- **Tags:** data, exploration
- **Related:** WSHED-44

NHDPlus (v2, what `fetch` uses) stops at the Canadian border apart from a
few huge flowline-less catchments. NHDPlus HR, the high-resolution
successor, is reportedly built for drainage basins that cross the border,
from data harmonised between the two countries (IJC Hydrographic Data
Harmonization Task Force). If it covers the Great Lakes, Lake Champlain and
the Columbia, Kootenai and Okanogan, it would join the basins that WSHED-44
finds separate and fill in Canadian land, in the same family of data, and
`pynhd` can already fetch it. Its catchments are also much finer.

Alternatives found 2026-11-29, if it does not: the Canadian Hydrospatial
Network (NRCan; catchments, flow direction, traversable network; partial
coverage, mostly in the east), the Great Lakes Hydrography Dataset
(binational, about 5,600 watersheds, coarse), provincial data (Ontario
Integrated Hydrology, BC Freshwater Atlas, Quebec GRHQ), and MERIT-Basins
(global, consistent across the border, catchments about 15 times larger
than NHDPlus's, reportedly non-commercial licence).

**What to do:** check NHDPlus HR's coverage north of the border for those
basins; fetch one small cross-border region (the Niagara, or the Okanogan)
and see how its identifiers, topology and catchments compare with NHDPlus
v2's; estimate what `fetch`, `network` and the cache would need to read it.

Output: a recommendation (adopt NHDPlus HR, near the border or everywhere;
use another source; or join basins by hand for WSHED-44), and follow-up
items.

## [WSHED-46] Find more corner cases for the distance rule

- **Status:** idea
- **Priority:** unknown
- **Size:** session
- **Depends on:** none
- **Tags:** exploration, test
- **Related:** WSHED-30, WSHED-32, WSHED-34, WSHED-41, WSHED-44

The test views so far are in Seattle, Rochester and New York because Jack
knows them (`TEST_CASES.md`). Look for the kinds of place that would break
the rule elsewhere: natural forks (Two Ocean Creek, the Okefenokee, the
Atchafalaya), deltas and tidal mazes (the Sacramento–San Joaquin), irrigation
networks and transfers across divides, closed basins, channels between the
Great Lakes, the Intracoastal Waterway, sheet flow and karst (the
Everglades). For each, fetch a small region, render it, and add it to
`TEST_CASES.md` with what it should show; open items for what breaks.

### Acceptance criteria
- [ ] At least five new cases outside Washington and New York in `TEST_CASES.md`, each with a fetch box, a view and the expected result
- [ ] An item for each case that renders wrongly

## [WSHED-47] Two-way sea routes

- **Status:** done
- **Priority:** unknown
- **Size:** session
- **Depends on:** none
- **Tags:** algorithm
- **Related:** WSHED-30, WSHED-41
- **Commits:** de2d780

Implements WSHED-30's plan with Jack's sea set. River distance becomes the
shorter of today's (downstream routes, one link) and a sea route: each side
down the tree to where it first enters the sea, plus the shortest path
between those points over the sea reaches, tree edges and links among them
taken both ways (`network.build_sea`, `sea_distances`; scipy Dijkstra,
chunked by source). Also adds `render --line-top`, and `-v` prints the
view's scale as `--line-threshold T --line-top T`, so before and after can be
rendered at one scale. scipy is now a listed dependency.

### Acceptance criteria
- [x] Queens: Flushing Bay vs Jamaica Bay is no longer a heavy line
- [x] Rochester, Steele Creek, Orcas and Puget views unchanged at a fixed scale
- [x] No `inf` border appears or disappears on New York or Washington
- [x] Jack reviews the renders and the code is committed

### Notes
- 2026-12-17: Results. New York: 4,429 sea reaches (1,717 shoreline, 892 in
  tidal areas, 1,820 beyond the box); 385 borders shortened by over
  1,000 km, 33 by 100–1,000, 403 by 10–100; none made finite. The big ones
  are water routes: Hudson side vs Long Island Sound rivers (Westchester,
  Berkshires) by about 1,362 km through Hell Gate; Queens Flushing vs
  Jamaica Bay from about 1,250 to 133–162 km; Hudson/Delaware/Mohawk divides
  by a constant 35.6 km and Passaic/Raritan by 31.6 km (the harbour's kills).
  Washington: 3,692 sea reaches; nothing shortened by more than 26 km.
  Distances cost 0.49 s on New York (0.16 s before) and 0.24 s on Washington.
- 2026-12-17: Orcas was already right after WSHED-41: tree distance runs
  either way along a chain, so with both ring ends linked one detour finds
  the shorter way round. The sea route helps only where a path needs two or
  more links, or a fork link backwards (Queens).
- 2026-12-17: Shoreline distances follow every wharf and inlet NHDPlus
  draws (the Queens route goes round Jamaica Bay's inner shore), so they
  run perhaps two or three times what a boat would go. Not addressed.
- 2026-12-17: Routes reach the sea down the tree only; a route that would
  reach it sooner through a fork outside the sea is not tried.
- 2026-12-17: Jack approved; closed.

## [WSHED-48] `fetch` is broken: the USGS WFS it uses has been retired

- **Status:** done
- **Priority:** P1
- **Size:** session
- **Depends on:** none
- **Tags:** fetch, data, bug
- **Related:** WSHED-1, WSHED-42, WSHED-43
- **Commits:** 3b69cc5

Every download `fetch` makes goes through `pynhd.WaterData`: flowlines,
catchments, waterbodies, areas and the HUC-8 boundary. Its service,
`api.water.usgs.gov/geoserver/wmadata/ows`, now answers 410 Gone: "This
service has been permanently removed. Please use the National Hydrologic
Geospatial Fabric Feature Data Service at api.water.usgs.gov/fabric/pygeoapi
instead." pynhd 0.20.0, the latest, still points at it. `render` on data
already fetched is unaffected, and the national VAA is cached in `cache/`.
Found 2026-12-18 trying to fetch a box three times New York's size.

### Acceptance criteria
- [x] `fetch --bbox` and `fetch --huc` work again
- [x] Re-fetching a known region (`data/washington` or a small one) gives the same reaches, catchments and waterbodies as the old data
- [x] A New York-sized fetch takes minutes, not hours

### Notes
- 2026-12-18: The replacement (OGC API Features, GeoJSON pages) has the same
  NHDPlusV2 layers under the same names (`nhdflowline_network`,
  `catchmentsp`, `nhdwaterbody`, `nhdarea`, `nhdplusv2-huc08`, also huc02 to
  huc12 and NHDPlus HR HUCs) and the same fields. But it is very slow: every
  request costs 20–120 s whatever the page size (24 catchments 21–50 s; a
  page of 100 or 500 in a 1° box 110–120 s; `limit=5000` refused). Four
  tiles in parallel took 160–180 s each and one returned 504. About
  20 minutes per square degree of catchments, so hours for New York.
- 2026-12-18: EPA still publishes NHDPlusV2 as bulk files per vector
  processing unit (VPU) at
  `dmap-data-commons-ow.s3.amazonaws.com/NHDPlusV21/Data/`, e.g.
  `NHDPlusMA/NHDPlusV21_MA_02_NHDSnapshot_04.7z` (50 MB; flowlines,
  waterbodies, areas) and `..._NHDPlusCatchment_01.7z` (143 MB). Download
  each VPU once into `cache/`, clip locally: fast for big regions, but a
  7z dependency, a VPU lookup and disk space.
- 2026-12-18: Jack chose the bulk files. Why the old service went: USGS
  says it was replaced by the Hydrologic Geospatial Fabric service, as part
  of moving its water APIs from GeoServer/WFS to OGC API services (other
  retirements announced with dates: the Observations API, 2026-10-19;
  WaterServices, 2027-02-22). Nothing found ties it to funding cuts or to
  load from AI crawlers.
- 2026-12-18: Done. New module `nhdplus_bulk.py`: VPU outlines from the
  GlobalData archive's BoundaryUnit; archive names found by listing the
  bucket; NHDSnapshot (NHDFlowline, NHDWaterbody, NHDArea) and
  NHDPlusCatchment (Catchment) extracted with `py7zr` (new dependency) into
  `cache/nhdplus/<VPU>/`, then read with a bbox and clipped. Flowlines are
  kept only if the VAA has them (the snapshot also holds off-network
  ones). `--huc` takes exactly 8 digits (it used to pad shorter codes with
  zeros); its outline is one request to the Fabric service's
  `nhdplusv2-huc08`, 25–70 s.
- 2026-12-18: The bulk catchments are traced from the 30 m grid (stair-step
  borders, about 4× the old vertices) and neighbours' shared edges differ in
  the last digits, which crashes render's polygon union. `fetch` snaps them
  to a 1 m grid in Albers and simplifies them as one coverage. Jack chose
  40 m from four renders of Seattle (old service; none; 30 m; 40 m). VPUs
  were made separately, so seam borders have different vertices on each
  side; simplified together they drifted apart and stopped touching, which
  broke the Susquehanna–Lake Ontario divide (VPU 02 against 04) into
  pieces. Catchments on a seam are now snapped to their neighbours across
  it first. 3 of 247,684 Northeast catchments still do not fit exactly
  (warned, not traced).
- 2026-12-18: Checks. Seattle box (`-122.45 47.5 -122.2 47.75`): the same
  reaches, catchments, waterbodies and areas as `data/washington`, the same
  lengths and attributes; catchment outlines differ only by the
  simplification. Finger Lakes (`-77.2 42.2 -76.2 42.8`, across the VPU
  02/04 seam): all 215 borders over 500 km in `data/new-york` present with
  the same distances. Timing, a box three times New York's area
  (`--bbox -82.0 37.5 -70.0 46.7`, VPUs 01, 02, 03N, 04, 05): 253,434
  reaches, 247,684 catchments; fetch 5.5 min with about 1.8 GB of downloads
  (before seam snapping), 4.6 min with the files cached; peak memory about
  5 GB, no swapping; first render at 2400×2400 87 s (734,974 edges,
  adjacency 28 s). `cache/nhdplus` is 3.6 GB for six VPUs.
- 2026-12-18: Fix: VPU 16 (Great Basin) spells its columns `ComID`,
  `AreaSqKm`, so joining it with others gave duplicate columns; each VPU's
  columns are now lower-cased before joining. Found fetching WA, OR and ID
  (`--bbox -124.9 41.9 -111.0 49.05`, VPUs 10U, 16, 17, 18): 273,980
  reaches, 271,548 catchments, 14.4 min with 1.3 GB of new downloads;
  render at 2800×2000 84 s (808,445 edges). 9 catchments do not fit their
  neighbours exactly.
