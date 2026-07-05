# Dark Site Finder — Project Handoff

A Python tool that finds nearby dark-sky locations reachable by car, for
astrophotography planning. This document captures the goal, every decision made
so far, the validated technical findings, and what's left to build. Hand it to
Claude Code and continue from here.

---

## 1. Goal

Given a starting location and a darkness requirement, return a ranked list of
real, drivable spots that meet the requirement — so you can decide where to
drive on a given night to shoot the night sky.

## 2. Spec (finalized)

**Inputs**
- `start` — starting coordinates `(lat, lon)`.
- `sqm_threshold` — minimum sky darkness, in **mag/arcsec²**. A spot qualifies
  when its `SQM >= sqm_threshold` (see the direction note in §4 — this is a
  darkness **floor**, not a ceiling, despite being informally called a "max").
- `max_drive_min` — *optional* maximum driving time in minutes.

**Output**
- A ranked list, one entry per distinct dark area, sorted by drive time:
  ```json
  [
    {"lat": 40.41, "lon": 23.89, "sqm": 21.4, "drive_min": 34},
    {"lat": 40.55, "lon": 23.61, "sqm": 21.8, "drive_min": 58}
  ]
  ```
- Coordinates returned are the **road-snapped** points (parkable, not a pixel in
  the sea or on a cliff), not the raw dark pixels.

**Edge cases to handle**
- Start point already passes the threshold → return it with `drive_min: 0`.
- Nothing qualifies in range → return an empty list (don't crash).
- A candidate with no drivable route → drop it (unreachable).

---

## 3. Architecture / pipeline

1. **Darkness data (local).** Download the light-pollution GeoTIFF once, sample
   SQM at any lat/lon with `rasterio`. Free and unlimited — never loop the hosted
   API for search.
2. **Candidate grid.** Build a grid (≈1–2 km spacing) over a bounding box around
   the start, sample SQM at each point, keep those passing the threshold.
3. **Prune by straight-line distance.** If `max_drive_min` is set, drop any
   candidate where `haversine(start, cand) > max_drive_min × ~100 km/h`. Road
   time can't beat straight-line time, so these can't make the budget — don't pay
   to route them.
4. **Cluster.** Dark pixels come in blobs. Cluster with DBSCAN and keep one
   representative (the darkest) per blob, so you don't route to 50 adjacent
   pixels of the same area.
5. **Route (matrix + snap + reachability, one call).** Send one origin → N
   candidates to the routing engine's table/matrix service. It returns drive time,
   the snapped road coordinate, and a null/no-route signal for unreachable points
   — all three needs in a single request.
6. **Filter + rank.** Drop candidates over `max_drive_min` and those snapped too
   far from a road (>1–2 km = no real access). Sort by drive time.

---

## 4. Key decisions & findings

### SQM direction (critical — easy to get backwards)
SQM in mag/arcsec² runs **higher = darker**. Pristine ≈ 22.0, dark rural ≈ 21.7,
suburb ≈ 19, city ≈ 18. A spot is dark *enough* when `SQM >= threshold`. The
input is informally called "maximum allowed SQM" but functions as a **floor**.
Getting the operator backwards silently returns the *brightest* sites while
looking like it works — guard against this.

### Routing engine: OSRM (default), Google as drop-in alternative
- **OSRM (Open Source Routing Machine)** — free routing engine over OpenStreetMap
  data. No API key, no billing, runs offline once self-hosted. Public demo server
  `router.project-osrm.org` works out of the box for testing.
- **Google Routes API** `computeRouteMatrix` — same 1-origin/N-destination shape,
  adds live traffic, but needs a Cloud project + key + billing. Note: the old
  Distance Matrix / Directions APIs are now Legacy; Routes API replaced them.
  ~$5 per 1000 elements (origins×destinations), 625 elements/request max; the
  old universal $200 credit was replaced (March 2025) by per-SKU free caps. A
  personal tool stays inside the free tier.
- **Decision:** build backend-agnostic. Develop/test on free OSRM; swap the one
  routing function to Google only if the absolute minutes matter at the budget edge.

### OSRM vs Google — validated on real routes (Thessaloniki area)
| Route | OSRM | Google (no traffic) | OSRM runs |
|---|---|---|---|
| → 40.31, 23.55 | 95 min | 75 min | +27% |
| → 40.10, 23.93 | 160 min | 122 min | +31% |
| → 40.23, 23.30 | 59 min | 49 min | +20% |

**Takeaways:**
- OSRM's public demo server runs **~20–30% high** on absolute time, worse on
  highway-heavy routes. Cause: the default car profile uses conservative fixed
  speeds and underestimates fast national roads / Egnatia Odos.
- **Ranking is identical** between engines — OSRM gets the *decision* right, only
  the *absolute minutes* wrong. Fine for sorting/nearest.
- For a hard time **budget**, correct the inflation: either self-host OSRM with a
  tuned car profile, scale OSRM times by ~0.78 (÷1.28) before the budget compare,
  or use the Google backend for the final filter.
- OSRM gives **free-flow** times (empty roads) — arguably *more* accurate for a
  1am stargazing drive than Google's traffic-aware daytime numbers.

### Reachability comes free from the router
The routing table/matrix response already snaps each point to the nearest road
and returns the snap distance + a no-route signal. So a separate Google Roads API
step is **not** needed. Validated snap distances (56 m / 247 m / 341 m) were all
well within a reasonable access cutoff.

---

## 5. Gotchas

- **Coordinate order.** OSRM uses `lon,lat`. Google and most humans use `lat,lon`.
  This is the #1 source of silent bugs — wrap conversions in a helper and test it.
- **Don't loop the hosted light-pollution API.** `lightpollutionmap.info/QueryRaster/`
  is key-gated at ~500 req/day — for one-off point lookups only, not search. Use
  the local GeoTIFF for the grid scan.
- **Public OSRM server** is best-effort: rate-limited, no uptime guarantee, not for
  production. Fine for dev. Self-host for anything real.
- **Data vintage.** The public Falchi World Atlas is 2015, so absolute Bortle/SQM
  reads slightly optimistic today. Fine for *comparing nearby sites*; note it in output.

---

## 6. Data sources

- **Light pollution GeoTIFF (SQM):** World Atlas 2015 zenith sky brightness,
  Falchi et al. 2016, GFZ Data Services — DOI `10.5880/GFZ.1.4.2016.001`. Global
  raster (~0.8 GB) of artificial zenith brightness in mcd/m².
- **SQM conversion:** convert luminance (mcd/m²) → mag/arcsec², adding the
  **+0.171168465** artificial-brightness offset that lightpollutionmap.info itself
  applies before conversion (accounts for natural sky background).
- **Roads:** OpenStreetMap. For self-hosted OSRM, grab a Greece extract (~250 MB)
  from Geofabrik (`https://download.geofabrik.de/europe/greece.html`).
- **Optional hosted point lookup (not for search):**
  `https://www.lightpollutionmap.info/QueryRaster/?ql=...&qt=point&qd=lon,lat&key=KEY`
  (email the site owner for a key; ~500 req/day free).

---

## 7. OSRM endpoint reference (as tested)

Public server, `driving` profile. Remember coords are `lon,lat`.

```bash
# Single route  → routes[0].duration (s), routes[0].distance (m)
curl "http://router.project-osrm.org/route/v1/driving/22.9444,40.6401;23.5500,40.3100?overview=false"

# Matrix, 1 origin → N candidates  → durations[0] = [0, t1, t2, ...] seconds
curl "http://router.project-osrm.org/table/v1/driving/22.9444,40.6401;23.5500,40.3100;23.9300,40.1000?sources=0&annotations=duration,distance"

# Nearest road (reachability)  → waypoints[0].location (snapped lon,lat) + .distance (m)
curl "http://router.project-osrm.org/nearest/v1/driving/23.5500,40.3100?number=1"
```

The **table** call is the workhorse — its response also carries the snapped
`destinations[i].location` and `.distance`, covering routing + snapping +
reachability in one request.

---

## 8. Code skeleton (starting point)

```python
import rasterio, numpy as np, requests
from sklearn.cluster import DBSCAN
from math import radians, sin, cos, asin, sqrt

GEOTIFF = "world_atlas_2015.tif"   # Falchi luminance raster (mcd/m²)
OSRM = "http://router.project-osrm.org"

def sqm_at(ds, lon, lat):
    row, col = ds.index(lon, lat)
    mcd = float(ds.read(1)[row, col])
    lum = (mcd + 0.171168465) / 1000.0            # verify unit/scale vs raster
    return -2.5 * np.log10(lum) + 12.6            # calibrate constant to atlas

def haversine_km(a, b):
    (la1, lo1), (la2, lo2) = a, b
    dlat, dlon = radians(la2-la1), radians(lo2-lo1)
    h = sin(dlat/2)**2 + cos(radians(la1))*cos(radians(la2))*sin(dlon/2)**2
    return 2*6371*asin(sqrt(h))

def candidate_grid(ds, start, radius_km, step_km, sqm_threshold):
    # build lat/lon grid in bbox around start, sample sqm_at, keep sqm >= threshold
    ...

def cluster_reps(points):                          # points: [(lat,lon,sqm), ...]
    labels = DBSCAN(eps=0.02, min_samples=3).fit_predict([[p[0], p[1]] for p in points])
    # per cluster, return the darkest point as its representative
    ...

def drive_times(start, dests):                     # OSRM table service
    pts = [start] + dests
    coords = ";".join(f"{lon},{lat}" for lat, lon in pts)   # OSRM = lon,lat
    r = requests.get(f"{OSRM}/table/v1/driving/{coords}",
                     params={"sources": "0", "annotations": "duration,distance"})
    d = r.json()
    durations = d["durations"][0][1:]              # seconds (None = unreachable)
    snapped   = d["destinations"][1:]              # {location:[lon,lat], distance:m}
    return durations, snapped

def find_dark_sites(start, sqm_threshold, max_drive_min=None):
    with rasterio.open(GEOTIFF) as ds:
        radius = (max_drive_min/60 * 100) if max_drive_min else 175   # km cap
        cands = candidate_grid(ds, start, radius, step_km=2, sqm_threshold=sqm_threshold)
    if max_drive_min:                                                 # prune §3.3
        cands = [c for c in cands if haversine_km(start, (c[0], c[1])) <= max_drive_min/60*100]
    reps = cluster_reps(cands)
    durations, snapped = drive_times(start, [(c[0], c[1]) for c in reps])
    out = []
    for c, dur, snap in zip(reps, durations, snapped):
        if dur is None: continue                                     # unreachable
        if snap["distance"] > 1500: continue                          # no road access
        mins = dur/60
        if max_drive_min and mins > max_drive_min: continue
        lon, lat = snap["location"]
        out.append({"lat": round(lat,5), "lon": round(lon,5),
                    "sqm": round(c[2],2), "drive_min": round(mins)})
    return sorted(out, key=lambda x: x["drive_min"])
```

> The SQM conversion constants are placeholders — **calibrate them against known
> points** (e.g. a spot the map reports as SQM 21.76) before trusting the numbers.

---

## 9. Next steps / open items

1. **Get the data:** download the Falchi 2015 GeoTIFF; confirm its units/scale and
   nail the SQM conversion against 2–3 reference points.
2. **Implement** `candidate_grid` and `cluster_reps` (the two stubs above).
3. **Tune** grid `step_km`, DBSCAN `eps/min_samples`, and the road-access cutoff.
4. **Budget correction:** decide how to handle OSRM's ~25% inflation — scale factor,
   tuned self-hosted profile, or Google backend. (Ranking is unaffected either way.)
5. **Add the Google backend** as a drop-in `drive_times` alternative for accurate
   absolute times; same signature.
6. **Self-host OSRM** (optional, for offline + no rate limits): Greece extract from
   Geofabrik → prebuilt OSRM Docker image (`osrm-extract` → `osrm-partition` →
   `osrm-customize` → `osrm-routed`) → point `OSRM` at `http://localhost:5000`.
7. **CLI / interface:** wrap `find_dark_sites` in a small CLI or notebook; consider
   outputting a map (folium) of the ranked spots.

---

## 10. Dependencies

```
rasterio        # sample the light-pollution GeoTIFF
numpy
scikit-learn    # DBSCAN clustering
requests        # OSRM / Google HTTP calls
# optional: folium (map output), docker (self-hosted OSRM)
```
