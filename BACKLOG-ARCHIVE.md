# Backlog archive — watershed_mapper

Prefix: WSHED · Archive of: BACKLOG.md · Schema: v1

## [WSHED-6] Pit filling

- **Status:** dropped
- **Priority:** P5
- **Size:** quick
- **Depends on:** none
- **Tags:** algorithm
- **Reason:** Not applicable to the vector pipeline — NHDPlus topology is
  pre-computed and pit-free.

Local minima in a DEM become single-cell watersheds. Survives from the old
raster pipeline.

## [WSHED-7] D8 flow direction / 4-connectivity rendering

- **Status:** dropped
- **Priority:** P5
- **Size:** quick
- **Depends on:** none
- **Tags:** algorithm
- **Reason:** Not applicable to the vector pipeline — boundaries now come from
  real catchment polygon edges.

Artefacts from the raster flow-routing and staircase boundary lines. Survives
from the old raster pipeline.

## [WSHED-8] Grid-boundary outlets / island mode

- **Status:** dropped
- **Priority:** P5
- **Size:** quick
- **Depends on:** none
- **Tags:** algorithm
- **Reason:** Not applicable to the vector pipeline — NHD outlets are real
  stream mouths.

Every grid-edge cell was a separate outlet, fragmenting watersheds. Survives
from the old raster pipeline.

## [WSHED-13] Colormap for the elevation background

- **Status:** dropped
- **Priority:** P5
- **Size:** quick
- **Depends on:** none
- **Tags:** rendering
- **Reason:** Not applicable — there is no elevation raster in the vector
  pipeline. If WSHED-11 is built this becomes part of it rather than its own item.

A `--colormap` flag for the raster elevation imshow. Survives from the old
raster pipeline.

## [WSHED-17] GeoTIFF input

- **Status:** dropped
- **Priority:** P5
- **Size:** quick
- **Depends on:** none
- **Tags:** ux, cli
- **Reason:** Not applicable — the pipeline now reads from NHDPlus directly.

rasterio-based DEM ingestion for real-world elevation data. Survives from the
old raster pipeline.

## [WSHED-20] Large-grid LineCollection scaling

- **Status:** dropped
- **Priority:** P5
- **Size:** quick
- **Depends on:** none
- **Tags:** performance
- **Reason:** No longer the bottleneck — LineCollection is still used, but the
  cost is now the adjacency build, not the draw call.

Concern about O(n) rendering for grids larger than 1000×1000. Survives from
the old raster pipeline.
