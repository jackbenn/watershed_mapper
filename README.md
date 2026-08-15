# Watershed Mapper

A command-line tool that takes a grid of elevation values, computes where
water would flow, and renders a map where line weight encodes **river
distance** between neighbouring grid cells.

The key idea: two adjacent cells that are far apart measured along the river
network (because water from each would have to travel far before merging) get
a heavy line drawn on their shared edge. Two cells whose rivers merge nearby
get a light or invisible line. Watershed boundaries — where water drains to
completely different outlets — have infinite river distance and are drawn at
maximum weight, making them the dominant visible feature.

![Example map](map.png)

---

## Installation

Requires Python 3.10+, numpy, and matplotlib.

```bash
pip install -e .
```

---

## Usage

### 1. Generate synthetic terrain

```bash
watershed-mapper generate [OPTIONS] > terrain.txt
```

Generates fractal terrain using the diamond-square algorithm and writes it to
stdout (or a file).

| Option | Default | Description |
|---|---|---|
| `--size N` | 65 | Grid side length. Rounded up to nearest 2^k+1 (e.g. 33, 65, 129, 257). |
| `--seed N` | random | Integer seed for reproducibility. |
| `--roughness R` | 0.5 | Fractal roughness. 0.0 = smooth Brownian; 1.0 = scale-invariant (very rough); >1.0 = extremely jagged. Negative = very smooth. |
| `--output FILE` | stdout | Write to file instead of stdout. |

```bash
# Reproducible 129×129 terrain
watershed-mapper generate --size 129 --seed 42 --output terrain.txt
```

### 2. Render a map

```bash
watershed-mapper render INPUT.txt [OPTIONS]
```

Reads a terrain file, computes the hydrology, and writes a PNG.

| Option | Default | Description |
|---|---|---|
| `--output FILE` | `map.png` | Output PNG path. |
| `--width PX` | 800 | Image width in pixels. |
| `--height PX` | 800 | Image height in pixels. |
| `--line-threshold T` | auto | River distance below which lines are invisible. |
| `--line-scale S` | auto | Controls how quickly lines grow to full width. |
| `--line-max-width W` | 3.0 | Maximum line width in points. |
| `--colormap NAME` | `terrain` | Matplotlib colormap for the elevation background. |

```bash
watershed-mapper render terrain.txt --output map.png

# Show only watershed boundaries (suppress intra-watershed detail)
watershed-mapper render terrain.txt --line-threshold 1000
```

### Quick start

```bash
watershed-mapper generate --seed 7 --output terrain.txt
watershed-mapper render terrain.txt
```

---

## Elevation file format

Plain text, written by `generate` and readable by `render`:

```
# optional comment lines
rows=65 cols=65
0.512341 0.489231 0.501842 ...
0.478291 0.523841 ...
...
```

Values are whitespace-separated floats. Row 0 is the top (north) of the grid.

---

## How it works

### Flow routing (D8)

Each interior cell routes water to whichever of its 8 neighbours has the
steepest downward slope. Cells on the grid boundary, and interior cells with
no downhill neighbour (local minima), become **outlets** — the roots of the
flow network.

### River distance

Following the flow directions produces a forest of trees, one per outlet. For
two neighbouring cells A and B in the same watershed:

```
river_distance(A, B) = depth[A] + depth[B] - 2 × depth[LCA(A, B)]
```

where `depth` is the path length to the outlet and `LCA` is the lowest common
ancestor (deepest shared node on the path to the outlet). This is the length
of the path you would travel following rivers from A down to the confluence
and back up to B.

Cells in different watersheds have `river_distance = ∞`.

LCA is computed with binary lifting (O(n log n) preprocessing, O(log n) per
query).

### Line width mapping

Each shared edge between 4-connected neighbours is drawn with width:

```
width(d) = 0                                              if d < threshold
         = max_width × (1 − exp(−(d−threshold) / scale))  otherwise
```

With auto-parameters, the threshold is set at the 25th percentile of finite
river distances and the scale is chosen so the median maps to 50% of
`max_width`. Infinite distances (watershed boundaries) always map to
`max_width`.

Lines are drawn along shared cell edges (not between centres), so they appear
as dividing boundaries rather than connections.

---

## Known limitations

- **No pit filling.** Interior local minima become their own single-cell
  watersheds, producing many small regions in rough terrain. A future version
  will add pit-filling (Priority-Flood algorithm).
- **Many boundary outlets.** Every grid-edge cell is a separate outlet, which
  fragments watersheds near the edges. A future "island mode" would wrap the
  terrain so the entire perimeter drains to one unified outlet.
- **4-connected drawing only.** Lines are drawn only along horizontal and
  vertical cell edges. Watershed boundaries that run diagonally appear as
  staircases. 8-connected drawing is planned.
- **No GeoTIFF input.** Only the native text format is supported. Real-world
  DEM input (via `rasterio`) is planned.

See `SPEC.md` for full design details and algorithm descriptions.
