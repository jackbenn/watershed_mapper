# Watershed Mapper

A command-line tool that downloads real river network data (NHDPlus), finds
which catchments are adjacent, and renders a map where **line weight encodes
river distance** between neighbouring catchments.

The key idea: two adjacent catchments that are far apart measured along the
river network (because water from each has to travel far before merging) get
a heavy line on their shared boundary. Two catchments whose rivers merge
nearby get a light or invisible line. Watershed boundaries — where water drains
to completely different outlets — have infinite river distance and appear at
maximum weight, making them the dominant visible feature.

![Example map](docs/example.png)

*Puget Sound and the Cascades: the heaviest line is the divide between the
Puget Sound basins and the Columbia. Rendered with
`watershed-mapper render data/columbia/ --bbox -123.1129 47 -120 48 --height 800`
from a fetch of `--bbox -123 45 -119 48`.*

---

## Getting started

### Setup

Requires Python 3.10+; `.python-version` pins 3.14. Dependencies include
numpy, matplotlib, geopandas, shapely, pyproj, pynhd and py7zr, all installed
from `pyproject.toml`. With [uv](https://docs.astral.sh/uv/):

```bash
uv venv
source .venv/bin/activate
uv pip install --only-binary :all: -e '.[dev]'
```

Without uv, name a Python of 3.10 or later (`python3.14`) in place of
`python3` if yours is older:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --only-binary :all: -e '.[dev]'
```

`--only-binary :all:` makes the installer take the newest version that has a
prebuilt wheel. Without it, on macOS 14 it picks netcdf4 and rasterio
releases whose wheels need macOS 15, and fails trying to compile them. The
`dev` extra adds pytest.

On Apple Silicon, use a native arm64 Python (uv's are). An Intel (x86_64)
build running under Rosetta, such as an older Anaconda install, reports itself
as macOS 10.16, so pip finds no pyproj wheel and fails trying to compile it
("proj executable not found"). Check with
`python3 -c "import platform; print(platform.machine())"`, which should print
`arm64`.

### Run

Fetch a small region, then render it:

```bash
watershed-mapper fetch --bbox -121.9 46.8 -121.7 46.9 --output data/rainier/
watershed-mapper render data/rainier/ --output renders/rainier.png -v
```

The first fetch downloads the Pacific Northwest's NHDPlus files (about 0.5 GB, several minutes); later fetches in the same region take seconds. The render takes about a second; open `renders/rainier.png`
to see Mount Rainier's glaciers with the divides between their valleys. Every
option is under [Usage](#usage).

### Test

```bash
pytest
```

The tests run offline in a couple of seconds and need no fetched data. They
cover river distance on small hand-built networks (the tree, forks and the
sea), line widths, Chaikin smoothing and the adjacency cache key.

### Not in this repo

- **The data.** `fetch` downloads NHDPlus from EPA's bulk files, so it needs
  the network the first time for each region. It writes GeoPackages to the `--output`
  directory (`data/` by default), with `downstream.csv`, `forks.csv` and `elevation.csv` beside them, and
  `render` caches the adjacency graph there as `adjacency.pkl`. All are
  ignored by git. `render` needs nothing outside that directory.
- **The download cache.** The first `fetch` creates `cache/` in the current
  directory. It holds the national NHDPlus value-added attribute table (about
  0.5 GB, through `pynhd`) and, in `cache/nhdplus/`, the NHDPlus shapefiles
  for each processing unit (VPU) a fetch has touched, about 0.2–0.5 GB each.
  Later fetches reuse them. It is ignored by git; delete it to free the
  space.

---

## Usage

### 1. Fetch data

Download and cache NHDPlus flowlines, catchments, waterbodies, and water
area polygons (sea, bays, wide rivers) for a region. Data is written to
GeoPackage files; subsequent runs skip the download. Running the same `fetch`
again on a directory from an older version adds only what is missing: the
`areas.gpkg` file, `downstream.csv`, `forks.csv`, the sink attributes in
`flowlines.gpkg` (these three from the cached VAA, so no new download), and
`elevation.csv` (from each region's attribute tables, about 25 MB each).

```bash
watershed-mapper fetch (--huc HUC | --bbox LON_MIN LAT_MIN LON_MAX LAT_MAX) [--output DIR]
```

| Option | Default | Description |
|---|---|---|
| `--huc HUC` | — | An 8-digit HUC-8 code (e.g. `02040101`, Delaware headwaters). Its outline comes from the USGS Hydrologic Geospatial Fabric service, which takes about a minute |
| `--bbox W S E N` | — | Bounding box in WGS-84 degrees |
| `--output DIR` | `data/` | Directory to write cached `.gpkg` files |

Exactly one of `--huc` or `--bbox` is required.

```bash
# By HUC
watershed-mapper fetch --huc 02040101 --output data/

# By bounding box (lon_min lat_min lon_max lat_max)
watershed-mapper fetch --bbox -123 45 -119 48 --output data/columbia/
```

### 2. Render

Read cached data and render a PNG map.

```bash
watershed-mapper render DATA_DIR [OPTIONS]
```

| Option | Default | Description |
|---|---|---|
| `--output FILE` | `renders/map.png` | Output PNG path. Missing folders are created; `renders/` is ignored by git |
| `--width PX` | `1600` | Image width in pixels |
| `--height PX` | `1200` | Image height in pixels |
| `--threshold-pct PCT` | `60` | Percentile of river distances below which borders are invisible. Higher = sparser map; lower = more faint borders, finer detail |
| `--line-threshold T` | auto | Override threshold with an absolute river distance in km |
| `--line-top T` | auto | River distance in km drawn at full width, instead of the 99.9th percentile of the view. With `--line-threshold`, fixes the scale so two renders can be compared; `-v` prints both for the current view |
| `--line-max-width W` | `3.0` | Maximum border line width in points |
| `--width-exponent E` | `1.5` | Shape of the width curve (see [Line width mapping](#line-width-mapping)). `1` keeps more of the fine divides as faint texture; higher keeps only the main ones |
| `--flowline-width W` | `0.4` | Stroke width for river flowlines in points; set to `0` to hide them |
| `--smoothing N` | `2` | Chaikin corner-cutting iterations applied to boundary lines (0 = off) |
| `--bbox W S E N` | — | Render only this WGS-84 box (same form as `fetch --bbox`). Line-width defaults are recomputed from the edges in view, so a crop shows finer structure rather than magnifying the full map |
| `--crs CRS` | auto | Rendering projection, as an EPSG code or PROJ string. Default: Albers Equal Area centred on the data (or the `--bbox` view), so north is up |
| `--no-attach-sinks` | off | Draw interior sinks as separate watersheds, ringed at full weight, instead of joining each to the nearest outside reach (see [Interior sinks](#interior-sinks)) |
| `--no-attach-orphans` | off | Draw each catchment with no flowline as a separate watershed, instead of attaching it where it would spill (see [Catchments with no flowline](#catchments-with-no-flowline)) |
| `--workers N` | one per core | Threads for building the adjacency graph; 1 runs serially |
| `--no-cache` | off | Rebuild the adjacency graph even when a valid cache exists |
| `--verbose`, `-v` | off | Print per-phase timing and the data bounds to stderr. The bounds line is in the form `--bbox` takes, so it can be copied and tweaked |

The first render of a data directory builds the adjacency graph (the slow
step) and caches it as `adjacency.pkl` beside the `.gpkg` files; later renders
reuse it. The cache is rebuilt automatically when the flowline or catchment
data changes.

```bash
watershed-mapper render data/   # writes renders/map.png

# Zoom in on a sub-region (print the data bounds with -v, then tweak them)
watershed-mapper render data/columbia/ -v
watershed-mapper render data/columbia/ --bbox -122.2 46.7 -121.3 47.2 --output renders/rainier.png

# Show only the larger divides
watershed-mapper render data/ --threshold-pct 80

# Keep more fine divides as faint texture
watershed-mapper render data/ --width-exponent 1

# Hide flowlines, show more borders
watershed-mapper render data/ --flowline-width 0 --threshold-pct 40
```

---

## How it works

### Data source

Flowlines, catchments, and waterbodies come from the USGS **NHDPlusV2**
dataset, from EPA's bulk downloads: one set of 7z archives per vector
processing unit (VPU, such as 02 Mid-Atlantic), downloaded once into
`cache/nhdplus/` and clipped to the region locally. (USGS retired the web
service `pynhd` used for this in 2026, and its replacement takes 20–120 s a
request; WSHED-48.) Each NHD reach has a `comid`, and `tocomid`, pointing
downstream, comes from the national value-added attribute table through
`pynhd`; each catchment polygon has a `featureid` matching its reach's
`comid`.

Catchments in the bulk files are traced from the 30 m elevation grid, so
their borders are stair-steps. `fetch` snaps them to a 1 m grid and
simplifies them as one coverage at 40 m, so neighbours keep sharing each
border exactly.

### River distance

For two adjacent catchments A and B in the same watershed:

```
river_distance(A, B) = dist_to_outlet[A] + dist_to_outlet[B]
                       − 2 × dist_to_outlet[LCA(A, B)]
```

where `dist_to_outlet` is the cumulative length (km) following the flow network
to the outlet, and `LCA` is the lowest common ancestor — the most downstream
reach that is an ancestor of both A and B. This equals the total river distance
you would travel going downstream from A to the confluence, then back upstream
to B.

Catchments in different watersheds have `river_distance = ∞`, unless a fork
or shoreline link joins them (see [Forks and canals](#forks-and-canals)
and [The sea](#the-sea)).

### Rivers leaving the box

A river that flows out of the fetched region does not end there. `fetch`
follows each one downstream through the national NHDPlus attribute table
(the VAA) to its real NHDPlus terminal and saves the reaches on the way, with
their lengths but no geometry, in `downstream.csv`. `render` adds them to the
network, so two tributaries that meet outside the box get their true river
distance rather than a full-weight divide. They are used only for distance
and never drawn.

NHDPlus chains the shoreline into flowlines too, so rivers that reach the
sea separately are usually joined along the coast: on the Columbia box,
nearly every river traces to one Pacific shoreline terminal, and the
Cascade divide between Puget Sound and the Columbia measures 2,000–3,000 km.
Real separate terminals, such as an island's own shoreline chain, stay at
`∞`.

### Interior sinks

Some reaches have no downstream reach in NHDPlus at all: streams that die
out in dry country, lakes with no mapped outlet, and engineered connections
NHDPlus leaves out (pump stations, culverts). Left alone, each would start
its own watershed and get a full-weight ring. So `render` attaches each one
to the nearest reach outside its own tree, measured from the end of its last
reach, and adds that straight-line gap to the distance. A small sink near a
river then reads as an ordinary tributary, while a large basin keeps a
visible outline, because catchments deep inside it are far from the sink.

Sinks are attached shortest gap first, never into a group of trees already
joined to them, so no loop can form; a sink may drain into another sink.
The ends of NHDPlus's shoreline chains (`Coastline` reaches) are never
attached. A stream that ends within 200 m of a `Coastline` reach but was not
routed into it, as happens on some Puget Sound islands, is joined to that
reach, so it is measured along the shore like its neighbours. Rivers cut off
at the edge of the fetch box are not sinks: they are traced to where they
really go (see [Rivers leaving the box](#rivers-leaving-the-box)). `-v` lists every attachment with its gap, and
`--no-attach-sinks` turns this off.

Making these borders finite shifts the percentile-based threshold, so a map
with many sinks lightens slightly overall.

### Catchments with no flowline

NHDPlus also has catchments with no flowline in them at all: closed
depressions, lava plains, playas. They are common in dry country: about
1,000 of them, 23,000 km², across Washington, Oregon and Idaho, most of
them on the Snake River Plain and in Oregon's high desert. `render`
attaches each to the neighbour it would spill into if it filled, the lowest
one, by priority-flood over the catchments that touch:

- Every border between a network catchment and an orphan is a candidate,
  at the elevation of that catchment's reach (`elevation.csv`: NHDPlus's
  smoothed minimum elevation).
- The lowest candidate wins: the orphan joins the tree there, at the
  straight-line distance from its centre to that reach, and takes that
  level. Its borders with other orphans become candidates at the same
  level, so an orphan surrounded by orphans spills through them.
- Ties go to the longest shared border, and corners do not count. Without
  `elevation.csv` every level is equal, so orphans attach by longest border
  alone.
- A group of orphans that touches no network catchment is rooted at its
  largest member, so it is drawn as one closed basin.

Any choice of neighbour closes the heavy lines that used to stop at an
orphan; the rule decides which way round it the divide runs, which matters
for large groups. `--no-attach-orphans` leaves each one on its own.

### Forks and canals

The comid/tocomid tree gives each reach one downstream reach, so where water
splits (a river braid, a delta, a tidal strait like Hell Gate, a canal
leaving a river) NHDPlus keeps the main branch and the minor branch gets no
upstream at all. `fetch` saves the missing links, each minor branch with the
reaches flowing into its fork, in `forks.csv`.

River distance follows the water: two routes, each going only downstream,
to a point where they meet. At a fork a route may take either branch, but no
route goes back upstream, so the shorter of the tree distance and a route
through one fork is used. Canals count as drainage in the direction NHDPlus
says they flow, which on the Erie Canal matches the locks. A canal summit,
where water leaves both ways, needs no special case: water from either side
never meets, so it stays a divide. Water upstream of the summit is close to
both sides, which is true.

NHDPlus's shoreline chains are one-way too, and a chain round an island can
end against another without being joined. Where one chain's last reach ends
at the start of another `Coastline` reach, the two are linked both ways,
since the sea has no downstream.

A link that would shorten distances by less than 5 km (most braids) is
skipped. Only one link is used per distance, except at sea (below).

### The sea

Once water reaches the sea it can travel along it either way. The sea is
the `Coastline` reaches, the reaches NHDPlus draws through any area polygon
(a bay, a tidal strait, a wide river) that touches a `SeaOcean` or `BayInlet`
polygon in `areas.gpkg`, and the shoreline chains' continuation beyond the
box. In New York that takes in the East and Harlem rivers, the harbour's
kills and the lower Hudson and Connecticut; NHDPlus has no tidal flag, so a
big river polygon touching the sea counts whole.

A second route is measured for each border: each side down the tree to where
it first enters the sea, plus the shortest path between those two points
over the sea reaches, every reach and link among them taken both ways. The
river distance is the shorter of this and the route above. In a tree the
path between two points is unique, so this only matters where links close a
loop: Flushing Bay and Jamaica Bay in Queens are measured out through Hell
Gate and the Narrows (about 130–160 km, round Jamaica Bay's shore) instead
of round Long Island (about 1,250 km). The route still follows water, never
land, so watersheds either side of an isthmus or a narrow island stay far
apart. Distances along the shore follow every inlet and wharf NHDPlus draws,
so they run longer than a boat would go.

LCA is computed with binary lifting (O(n log n) preprocessing, O(log n) per
query).

### Line width mapping

Each shared boundary between adjacent catchments is drawn with width:

```
f(d)     = clip(ln(d / threshold) / ln(top / threshold), 0, 1)
width(d) = 0                          if d < threshold
         = max_width × f(d)^exponent  otherwise
```

`threshold` is the `--threshold-pct` percentile of the finite river
distances in view, and `top` the 99.9th percentile. Width rises evenly in log
distance from nothing at the threshold to full width at `top`, so equal
steps in width are equal *ratios* of distance, and the widths span the whole
range: on the Columbia box the Cascade divide between Puget Sound and the
Columbia (about 3,000 km) is clearly heavier than a divide between two
tributaries (tens of km). `--width-exponent` (default 1.5) thins the low end;
`1` is straight in log distance.

Lines also fade as they thin, from 20% opacity at the thinnest to solid at
full width, so a low threshold adds fine divides as texture without
crowding the main ones.

### Projection

Maps are drawn in an Albers Equal Area projection centred on the region being
rendered: its central meridian runs through the middle of the view and its
standard parallels are fitted to the view's latitude range. North is straight
up along the centre line; near the left and right edges it tilts slightly,
as it must in any projection that preserves shape and area. Pass `--crs` for
a fixed projection, e.g. `--crs EPSG:5070` (US-wide Albers, which rotates
regions far from 96°W).

### Waterbodies

NHDPlus waterbodies, and NHD area polygons for the sea, bays and wide rivers,
are drawn by type:

- **Lakes, reservoirs, sea, bays and wide rivers** are filled in water blue
  *over* the boundary lines.
  Borders that run into a lake are kept whole, with their real river
  distance; the fill hides the part in the water.
- **Glaciers** (`Ice Mass`) get a pale near-white fill *beneath* the lines,
  so the divides between glacier-fed valleys still show.
- **Marshes and playas** get a faint sage tint beneath the lines.

Water polygons and flowlines come whole from NHDPlus, so many run past the
fetched region. They are clipped to the land plus the fetch box, which
`render` recovers from the catchments (each catchment touches the box). Open
water inside the box, such as Puget Sound between catchments, is kept.
