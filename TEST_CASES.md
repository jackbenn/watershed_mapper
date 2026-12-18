# Test cases: places where the distance rule matters

Views to render when the river-distance rule changes. Each case gives
where it is, what's there, what the map should show, and where it
stands. Seattle, Rochester and New York are here because Jack knows them;
the list at the end names kinds of place still to find (WSHED-46).

Status is as of WSHED-30 (2026-12-17), unless dated otherwise.

## The rules being tested

- **Rivers and canals are one-way.** Water follows NHDPlus's flow direction
  and never goes upstream. At a fork it may take either branch (WSHED-41).
- **Canals count as drainage in the direction they flow.** Jack's lock
  logic: a stretch whose locks step down one way is ordinary drainage. A
  summit level, with locks stepping down both ways, is a divide, and the
  one-way rule makes it one by itself.
- **The sea is two-way** (WSHED-30). Once water reaches the sea it can
  travel along it in either direction, measured along the reaches NHDPlus
  draws through the water. The sea is the `Coastline` reaches plus the
  reaches through any area polygon touching a `SeaOcean` or `BayInlet`
  polygon (Jack's choice, 2026-12-17).
- **Never across land.** Watersheds on either side of an isthmus or a narrow
  island are not close, however near they are in a straight line. This is
  why WSHED-30's straight-line options are out.

## Commands

Data directories come from:

```
watershed-mapper fetch --bbox -79.8 40.45 -71.8 45.05 --output data/new-york
watershed-mapper fetch --bbox -124.9 45.5 -116.9 49.0 --output data/washington
```

Render a case with `watershed-mapper render <data> --bbox <box> --width W
--height H`. Line widths are scaled per view from percentiles, so a change
that removes a view's heaviest lines also redraws the rest. To compare
before and after, render both with the same scale: `-v` prints the view's
scale as `--line-threshold T --line-top T`, to pass to the other render.

## New York

### Hell Gate and the Harlem River
- **View:** `data/new-york`, `--bbox -74.05 40.7 -73.8 40.9`, 1200×960.
- **What's there:** the Harlem River meets the East River at Hell Gate
  (node 200090053). NHDPlus's main path goes south to the Battery (26408400).
  The minor branch goes east to Throgs Neck (26408402).
- **Should show:** no heavy line between the Bronx and Manhattan or Randalls
  Island. The water really splits there.
- **Status:** fixed by WSHED-41. Before, the Harlem side measured 1,393 km
  round Long Island.

### Queens: Flushing Bay against Jamaica Bay
- **View:** as for Hell Gate.
- **What's there:** Flushing Bay drains east to Throgs Neck. Jamaica Bay is on
  the south shore. NHDPlus's shoreline chain runs one way: from the Battery
  along the south shore, round Montauk, back along the north shore.
- **Should show:** a light line. By water the two are a few tens of km apart:
  down the East River, past the Battery, out through the Narrows.
- **Status:** fixed by WSHED-30: about 1,250 km before, now 133–162 km. The
  route is right (Hell Gate, the East River, the Brooklyn shore, Coney
  Island, round Jamaica Bay); it is long because the `Coastline` reaches
  follow every wharf and inlet.

### Westchester: the Hudson against Long Island Sound
- **View:** none fixed yet; north of the Hell Gate box.
- **Should show:** a moderate line, measured by water through Hell Gate
  rather than round Long Island.
- **Status:** fixed by WSHED-30 (WSHED-41 had improved it): borders from the
  Hudson side to the Sound's rivers dropped by about 1,360 km, view
  `--bbox -74.3 40.5 -71.8 41.4`, 1600×800.

### Western Long Island: north shore against south shore
- **Should show:** a distance by water through the harbour and the East
  River, not round Montauk.
- **Status:** fixed by WSHED-30. The north–south divide now thickens
  eastward, with distance from the harbour; the far east end goes round
  Montauk, which is shorter there.

## Rochester and the Erie Canal

### The Genesee crossing and Red Creek
- **View:** `data/new-york`, `--bbox -78.0 42.9 -77.3 43.3`, 1400×1000.
- **What's there:** the canal flows east from Lockport into the Genesee
  (904130059, a minor branch). A minor branch of the Genesee (904130054)
  then carries water east in the canal, past Rochester to Lyons, and on
  through the Seneca and Oswego rivers to Lake Ontario. Locks 32 and 33 step
  down eastbound, so the direction is right. Red Creek (15537431) enters the
  canal.
- **Should show:** no ring on the Genesee side of Red Creek, because Genesee
  water reaches the canal through the fork.
- **Status:** fixed by WSHED-41. Unchanged by WSHED-30 (renders identical).

### The canal's own catchments east of Rochester
- **View:** as above.
- **What's there:** three narrow rings along the canal, at about
  -77.561,43.086, -77.522,43.067 and -77.444,43.089, plus the east side of
  Red Creek's basin. Their water goes east with the canal. The land round
  them drains north to Lake Ontario through Irondequoit Creek and others, so
  the two meet only in the lake, 320–360 km round.
- **Should show:** the rings, by the rules above. They're the strip of land
  that drains into the canal. The small creeks NHDPlus routes into the canal
  (21633893, 21633923) could be real feeders or culverts NHDPlus didn't map;
  NHDPlus has no stretch of creek past the canal within 2 km.
- **Status:** shown. Whether canal catchments should be drawn this way is a
  display question, still open.

### The Rome summit
- **View:** none fixed yet; roughly `--bbox -75.6 43.1 -75.3 43.3`.
- **What's there:** the Erie Canal's summit level, with water leaving east to
  the Mohawk and west to Wood Creek.
- **Should show:** a divide. NHDPlus doesn't connect the two there, so the
  one-way rule keeps it.
- **Status:** expected to hold; not rendered.

### Steele Creek, near Ilion
- **View:** `data/new-york`, `--bbox -75.4 42.75 -74.85 43.1`, 1200×960.
- **What's there:** a small minor branch (8085911, about 7 km² above the
  fork) from the Mohawk side to the Susquehanna.
- **Should show:** the Mohawk–Susquehanna divide (about 3,860 km) intact,
  except a few km at the fork, since only water above it can go either way.
- **Status:** as intended under WSHED-41, unchanged by WSHED-30. Following every fork both ways (an
  earlier prototype) erased about 100 km of the divide.

## Washington

### Orcas Island (San Juans)
- **View:** `data/washington`, `--bbox -123.2 48.4 -122.6 48.8`, 1200×1200.
- **What's there:** two shoreline arcs, each ending at its own terminal:
  23953897…23953891 (7 reaches, 61 km) and 23953893, 23953895 (2 reaches,
  57 km). One arc's end touches the other's start.
- **Should show:** island borders measured along the shore by the shorter
  way round, not infinite.
- **Status:** done by WSHED-41. Tree distance runs either way along a
  chain, so with both ends joined the shorter way round was already found;
  WSHED-30 changes nothing here (renders identical).

### The Lake Washington Ship Canal
- **View:** none fixed yet; Seattle, roughly `--bbox -122.45 47.6 -122.2 47.72`.
- **What's there:** the outlet of Lake Washington through Lake Union to Puget
  Sound. It's NHDPlus's main path (24537870 … 24537862), coded
  `ArtificialPath` and `StreamRiver`, not `CanalDitch`.
- **Should show:** drainage; Lake Washington's basin drains through it.
- **Status:** drainage under every rule tried; not rendered as a case.

### Puget Sound inlets
- **What's there:** rivers on opposite sides of an inlet are measured all the
  way round it along the shore. Chico and Curley Creeks on Kitsap drain to
  their own shoreline chain (378 reaches), so their borders with the east
  side were infinite.
- **Should show:** round the inlet is correct (never across land). Separate
  chains should be joined if they touch.
- **Status:** unchanged by WSHED-30 (view `--bbox -122.65 47.30 -122.0
  47.75`, 1200×1100, renders identical).

### Banks Lake and the Grand Coulee
- **View:** `data/washington`, `--bbox -119.75 47.2 -118.6 48.1`, 1200×1400.
- **What's there:** NHDPlus routes Banks Lake south via the Main Canal to
  Crab Creek. A minor branch (connector 24964139) leaves node 50018864. The
  Lower Grand Coulee lakes (sink 23096902) are attached across a ridge.
  Catchments with no flowline (Soap Lake's basin, -81506, and -81690) are
  dropped.
- **Should show:** the real closed basins and the scablands' drainage.
- **Status:** forks are followed since WSHED-41. The sink attachment
  (WSHED-34) and the missing catchments (WSHED-40) are open.

## Elsewhere, not fetched

### Chicago Sanitary and Ship Canal
- **What's there:** reversed in 1900. The Chicago River now drains through
  the Des Plaines and Illinois to the Mississippi. Both locks (the Chicago
  Harbor lock and Lockport) step down away from Lake Michigan.
- **Should show:** Chicago in the Mississippi basin, separated from the Lake
  Michigan side.
- **Status:** not checked; it depends on how NHDPlus routes it.

### Sea-level canals (Cape Cod, Chesapeake & Delaware)
- **Should show:** sea, two-way: they have no locks and no summit.
- **Status:** not checked. They count as sea only if NHDPlus draws them
  through an area polygon touching the sea.

## Kinds of place still to find (WSHED-46)

- **Natural forks:** Two Ocean Creek at the Parting of the Waters (Wyoming)
  splits between the Atlantic and Pacific. The Okefenokee Swamp drains both
  to the Suwannee and to the St Marys. The Atchafalaya takes part of the
  Mississippi.
- **Deltas and tidal mazes:** the Sacramento–San Joaquin Delta and the
  Mississippi delta, with many forks, tidal channels and pumped exports.
- **Large irrigation and water-transfer networks:** the Central Valley, the
  Imperial Valley and the All-American Canal, and tunnels and pipelines
  across divides (Colorado–Big Thompson).
- **Closed basins:** Harney Basin, Summer Lake, Lake Abert, the Great Salt
  Lake (WSHED-34).
- **Connecting channels between big lakes:** the St Clair and Detroit rivers,
  and the Niagara with the Welland Canal.
- **The Intracoastal Waterway:** sea or canal, depending on the stretch.
- **Sheet flow and karst:** the Everglades, and Florida's springs.
- **Borders with Canada:** basins that leave the US separately (WSHED-44).
