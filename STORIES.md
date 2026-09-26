# Stories / Next Steps

Stories are roughly ordered by interest within each group.
Items marked **[OBSOLETE]** survive from the old raster pipeline and no longer apply.

---

## Data & fetch

**Multi-HUC stitching** — `fetch` currently downloads one HUC-8 or one bounding
box at a time. Supporting a list of HUCs (or a HUC-4/HUC-2 code that expands to
its constituent HUC-8s) and merging the resulting GeoPackages would make it easy
to render full river basins without manually picking a bbox.

**Clean region boundaries** — a bbox fetch clips catchment polygons at the box
edge, producing a ragged diagonal boundary (visible on the Columbia map). A
HUC-based fetch always produces clean watershed-aligned edges. Detecting and
warning when a bbox clips catchments mid-polygon would be a useful first step.

**Incremental cache** — re-running `render` recomputes the full adjacency and
distance graph from scratch each time. Caching the edge list (AdjEdge pickled
alongside the gpkg files) would make iterating on rendering parameters much
faster.

---

## Algorithm

**Shoreline ring-distance (Phase 2)** — currently, pairs of catchments whose
shared boundary crosses a waterbody are dropped entirely, and the waterbody fill
masks the gap. For narrow isthmuses or inlets this produces a flat opaque stripe
where a gradient would be more informative. An alternative: compute river
distance around the shoreline ring (following the lake boundary) so that
opposite-bank catchments get a large but finite distance rather than infinity.

**Stream-order weighting** — river distance counts all reaches equally by
length. Weighting by Strahler or Shreve stream order so that larger rivers
"count more" per km might produce a more visually intuitive gradient, with
main-stem crossings reading as stronger divides than crossing a headwater
tributary.

**[OBSOLETE] Pit filling** — local minima in a DEM become single-cell
watersheds. Not applicable: NHDPlus topology is pre-computed and pit-free.

**[OBSOLETE] D8 flow direction / 4-connectivity rendering** — artefacts from the
raster flow-routing and staircase boundary lines. Not applicable: boundaries now
come from real catchment polygon edges.

**[OBSOLETE] Grid-boundary outlets / island mode** — every grid-edge cell was a
separate outlet, fragmenting watersheds. Not applicable: NHD outlets are real
stream mouths.

---

## Rendering

**SVG output** — the current pipeline is all vector geometry internally; emitting
SVG instead of (or alongside) PNG would give lossless output that scales to any
size and can be edited in Illustrator/Inkscape.

**Flowline width by stream order** — flowlines are currently uniform width.
Encoding Strahler order or upstream drainage area as stroke width would make the
river hierarchy visible at a glance and give the map a more traditional look.

**Elevation / hillshade background** — a DEM-derived hillshade or hypsometric
tint behind the watershed lines would add terrain context. Could be fetched from
3DEP/SRTM for the same bbox.

**Cartographic extras** — scale bar, north arrow, basic title/attribution. Low
priority but useful for sharing output images.

**[OBSOLETE] Colormap for elevation background** — `--colormap` flag for the
raster elevation imshow. Not applicable: there is no elevation raster in the
vector pipeline.

---

## UX / CLI

**Distance distribution preview** — before committing to a full render, print
(or plot) a histogram of finite river distances and show where the current
`--threshold-pct` falls. Would make tuning the threshold much less of a
guess-and-check process.

**Progress bar** — the adjacency spatial join and geometry intersection loop are
the slow steps on large regions. A simple tqdm progress bar would make the wait
less opaque.

**`--crs` option** — the rendering CRS is hardcoded to Albers CONUS (EPSG:5070),
which distorts non-CONUS regions. Exposing `--crs` and auto-detecting a sensible
default from the data extent would support Alaska, Canada, and international
data.

**[OBSOLETE] GeoTIFF input** — rasterio-based DEM ingestion for real-world
elevation data. Not applicable: the pipeline now reads from NHDPlus directly.

---

## Performance

**Parallelise adjacency loop** — the per-pair geometry intersection
(`boundary.intersection`) is the bottleneck for large regions. It is
embarrassingly parallel and could be distributed across cores with
`multiprocessing` or `joblib`.

**Lazy geometry projection** — all edge geometries are projected to the rendering
CRS at render time even if many will be filtered out (zero width). Projecting
only the visible edges would save some work on sparse maps.

**[OBSOLETE] Large-grid LineCollection scaling** — concern about O(n) rendering
for grids > 1000×1000. Not applicable: LineCollection is still used, but the
bottleneck is now the adjacency build, not the draw call.
