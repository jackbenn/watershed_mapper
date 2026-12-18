# Watershed Mapper — Specification v0.1

## 1. Purpose

`watershed-mapper` is a command-line tool that:

1. Accepts a grid of elevation values
2. Computes hydrological flow routing (where water drains)
3. Renders a PNG map where the line weight between adjacent grid cells encodes
   the **river distance** between them — making watershed boundaries visible as
   heavy lines and intra-watershed proximity visible as thin or invisible lines

---

## 2. CLI Interface

### 2.1 Subcommands

```
watershed-mapper generate [OPTIONS]             # Generate synthetic terrain
watershed-mapper render   [OPTIONS] INPUT.txt   # Render a terrain file to PNG
```

### 2.2 `generate` options

| Option            | Default  | Description                                          |
|-------------------|----------|------------------------------------------------------|
| `--size N`        | 65       | Grid is N×N; rounded up to nearest 2^k + 1 (e.g. 33, 65, 129) |
| `--seed N`        | random   | Integer RNG seed for reproducibility                 |
| `--roughness R`   | 0.5      | Terrain roughness [0.0–1.0]; higher = more jagged    |
| `--output FILE`   | stdout   | Write terrain to file instead of stdout              |

### 2.3 `render` options

| Option                  | Default     | Description                                              |
|-------------------------|-------------|----------------------------------------------------------|
| `--output FILE`         | `map.png`   | Output PNG path                                          |
| `--width PX`            | 800         | Image width in pixels                                    |
| `--height PX`           | 800         | Image height in pixels                                   |
| `--line-threshold T`    | auto        | River distance below which lines are invisible (float)   |
| `--line-top T`          | auto        | River distance drawn at full width (float)                |
| `--line-scale S`        | auto        | Controls how quickly lines reach full width (float)      |
| `--line-max-width W`    | 3.0         | Maximum rendered line width in points                    |
| `--colormap NAME`       | `terrain`   | Matplotlib colormap name for elevation background        |

---

## 3. Data Formats

### 3.1 Native elevation format (`.txt`)

```
# Optional comment lines (start with #)
rows=<R> cols=<C>
<e_00> <e_01> ... <e_0,C-1>
<e_10> <e_11> ... <e_1,C-1>
...
<e_R-1,0> ... <e_R-1,C-1>
```

- Values are whitespace-separated floating-point elevations
- Row 0 is the top of the grid (north); row R−1 is the bottom (south)
- No geographic projection in v0.1; all cells are assumed to have uniform
  spacing of 1.0 unit

### 3.2 Future formats (not in v0.1)

- GeoTIFF via `rasterio` (real-world SRTM/3DEP data)

---

## 4. Algorithms

### 4.1 Terrain Generation (Diamond-Square)

Produces fractal terrain on a (2^k + 1) × (2^k + 1) grid.

**Initialization**: set the four corner cells to independent uniform random
values in [0, 1].

**Iterative refinement** (step size `s`, starting at grid_size − 1, halved
each iteration):

- **Diamond step**: for each axis-aligned square of side `s`, set its center
  to the mean of its four corners plus a random offset drawn from
  Uniform(−scale, +scale).
- **Square step**: for each edge midpoint of the diamonds just created, set
  its value to the mean of its 2–4 existing neighbors (fewer at grid
  boundaries) plus a random offset from Uniform(−scale, +scale).
- **Scale reduction**: after each full iteration multiply scale by
  2^(−roughness).

Output is normalized to [0, 1] by a linear rescale.

**Size rounding:** if the requested `--size N` is not of the form 2^k + 1,
it is silently rounded up to the next valid size. The `--help` text notes
this. The output header records the actual size used.

Complexity: O(n) where n = rows × cols.

---

### 4.2 Flow Direction (D8)

For each grid cell (r, c), examine all 8 neighbors. The **flow direction** is
the neighbor with the greatest elevation drop (steepest descent). Ties are
broken by a fixed priority order: N, NE, E, SE, S, SW, W, NW.

Cells that have **no lower neighbor** (local minima, plateaus that are lower
than all neighbors) or that lie on the **grid boundary** are designated
**outlets** (sinks). They do not flow to any other cell.

Result: `flow_to[r][c]` = (row′, col′) of the downstream cell, or `None` for
outlets.

Edge weight: 1.0 for orthogonal flow (N/E/S/W), √2 for diagonal flow
(NE/SE/SW/NW).

Complexity: O(n).

---

### 4.3 Flow Tree

Following `flow_to`, each non-outlet cell has exactly one downstream
neighbour. The result is a **forest** (one tree per outlet, rooted at the
outlet). Each tree encodes a complete watershed.

Represented as:
- `parent[r][c]` = (row′, col′) or `None`
- `children[r][c]` = list of (row′, col′) cells that flow into (r, c)
- `edge_weight[r][c]` = length of the edge from (r, c) to its parent

Complexity: O(n).

---

### 4.4 Depth and Watershed Assignment

A single topological traversal (outlets first, then cells ordered by
increasing distance from their outlet):

```
depth[outlet] = 0
watershed[outlet] = outlet

for each cell in topological order (upstream to downstream):
    depth[cell] = depth[parent[cell]] + edge_weight(cell → parent)
    watershed[cell] = watershed[parent[cell]]
```

`depth[r][c]` is the total path length from cell (r, c) to its watershed
outlet.

Complexity: O(n).

---

### 4.5 River Distance Between Neighboring Cells

For two 4-connected grid neighbors A and B:

**Different watersheds:**
```
river_distance(A, B) = ∞
```

**Same watershed:**
```
river_distance(A, B) = depth[A] + depth[B] − 2 × depth[LCA(A, B)]
```

where `LCA(A, B)` is the **Lowest Common Ancestor** of A and B in the flow
tree — the deepest node that is an ancestor of both.

> **Why this works:** `depth` measures distance to the outlet (root). The
> river path from A to B goes: A → upstream … → LCA → … → B. The length of
> that path equals the total depth of A plus the total depth of B, minus twice
> the shared tail from LCA to the outlet.

**LCA algorithm:** Binary lifting. Each node stores ancestors at distances
1, 2, 4, 8, … steps (a sparse table), built in a single BFS/DFS from each
root. Each query then walks up the table in O(log n). Building the table is
O(n log n); each of the O(n) queries is O(log n).

Complexity: O(n log n) preprocessing + O(n log n) for all neighbor-pair
queries. Simpler to implement than Tarjan's offline algorithm; can be
revisited if performance on large grids becomes a concern.

---

### 4.6 Line Width Mapping

Given river distance `d` for a neighbor pair, the rendered line width is:

```
line_width(d) = 0                                      if d < threshold
              = max_width × f((d − threshold) / scale) otherwise
```

where `f: [0, ∞) → [0, 1]` is a monotonically increasing saturation function.
Default:

```
f(x) = 1 − exp(−x)       # exponential saturation
```

Other candidates for experimentation:

```
f(x) = x / (1 + x)       # rational
f(x) = tanh(x)            # hyperbolic tangent
```

**Auto-threshold:** if `--line-threshold` is not specified, set threshold to
the 25th percentile of all finite river distances across neighbor pairs.

**Auto-scale:** if `--line-scale` is not specified, set scale so that
`f((median_finite_distance − threshold) / scale) = 0.5`, i.e. median distance
maps to half of max width.

---

## 5. Rendering

1. Create a matplotlib figure of the requested pixel dimensions.
2. Draw a background image of the elevation grid using `imshow` with the
   chosen colormap.
3. For each pair of 4-connected neighbors, draw a segment along their
   **shared edge** (not between cell centres) so that heavy lines appear as
   dividing boundaries rather than connections:
   - Horizontal pair (r,c)↔(r,c+1): **vertical** segment at x = c+1,
     y ∈ [R−r−1, R−r].
   - Vertical pair (r,c)↔(r+1,c): **horizontal** segment at y = R−r−1,
     x ∈ [c, c+1].
4. Collect all segments with non-zero width into a `LineCollection`
   (matplotlib), passing per-line widths via the `linewidths` parameter.
   Draw in a single call.
5. Save as PNG.

Cell (r, c) occupies the rectangle x∈[c, c+1], y∈[R−r−1, R−r], with row 0
at the top of the figure (y = R).

Complexity: O(n) (LineCollection renders all segments in one draw call).

---

## 6. Complexity Summary

| Step                          | Complexity       |
|-------------------------------|------------------|
| Terrain generation            | O(n)             |
| D8 flow direction             | O(n)             |
| Flow tree construction        | O(n)             |
| Depth + watershed assignment  | O(n)             |
| Binary lifting (LCA table)    | O(n log n)       |
| River distance computation    | O(n log n)       |
| Line width mapping            | O(n)             |
| Rendering (LineCollection)    | O(n)             |
| **Total**                     | **O(n log n)**   |

---

## 7. Module Structure

```
watershed_mapper/
├── __main__.py     # CLI entry point (argument parsing, subcommand dispatch)
├── generate.py     # Diamond-square terrain generation
├── formats.py      # Read/write native .txt format
├── hydrology.py    # D8, flow tree, depth, watershed assignment, Tarjan LCA,
│                   # river distance computation
├── render.py       # Matplotlib rendering pipeline
└── utils.py        # Shared helpers (grid neighbour iteration, etc.)
```

---

## 8. Known Limitations and Future Work

- **4-connectivity for line drawing (v0.1):** only horizontal and vertical
  neighbour pairs get lines. Watershed boundaries that run diagonally across
  the grid will appear as staircase artifacts. Possible mitigations (deferred):
  - Add 8-connected line drawing
  - Sub-pixel boundary smoothing or contour tracing

- **D8 uses 8 flow directions** even in v0.1, so flow routing itself is
  realistic; only the rendering is restricted to 4 directions.

- **Grid-boundary outlets cause edge artifacts (v0.1):** every cell on the
  grid boundary is treated as an outlet, so rivers drain off all four edges.
  This produces many small watersheds near the boundary that do not reflect
  realistic geography. Future versions should offer alternative boundary
  treatments:
  - **Island mode:** the terrain generator wraps elevations so the perimeter
    is at a fixed low elevation (e.g. sea level = 0), producing a single
    contiguous ocean outlet around the island. The algorithm may need
    adjustment to treat all zero-elevation boundary cells as one unified
    outlet rather than many separate ones.
  - **Inland-lake / flat-water mode:** contiguous flat regions (e.g. a lake)
    should be treated as a single merged watershed node so that all
    neighboring points on the lake shore are considered adjacent in river
    distance. This interacts with pit-filling.
  - **Open-boundary mode (current):** water drains off whichever edge it
    reaches — simplest to implement, least realistic.

- **Pit filling not implemented:** local minima become single-cell watersheds
  (one-cell outlets). Real-world DEMs often need pit-filling as a preprocessing
  step.

- **GeoTIFF input** (via `rasterio`) deferred to a future version.

- **Interactive visualization** deferred to a future version.

- **Large-grid rendering:** `LineCollection` with per-line widths is O(n) and
  should scale well, but should be profiled for grids > 1000×1000.
