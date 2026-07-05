"""End-to-end pipeline: grid -> prune -> cluster -> route -> filter -> rank."""

from __future__ import annotations

from .geo import LatLon, haversine_km
from .grid import bbox_around, candidate_grid, cluster_reps
from .routing import Backend, OSRMBackend
from .sqm import ZP, read_sky_window

DATA_VINTAGE_NOTE = (
    "SQM from Falchi World Atlas 2015; absolute darkness reads slightly "
    "optimistic today. Reliable for comparing nearby sites."
)


def find_dark_sites(
    geotiff: str,
    start: LatLon,
    sqm_threshold: float,
    max_drive_min: float | None = None,
    *,
    step_km: float = 2.0,
    fallback_radius_km: float = 175.0,
    road_access_max_m: float = 1500.0,
    prune_speed_kmh: float = 120.0,
    cluster_eps_km: float = 2.5,
    cluster_min_samples: int = 3,
    backend: Backend | None = None,
    zp: float = ZP,
) -> list[dict]:
    """Return drivable spots meeting a darkness floor, ranked by drive time.

    ``sqm_threshold`` is a **floor**: a spot qualifies when ``sqm >= threshold``
    (higher SQM = darker). ``max_drive_min`` is optional; when omitted the search
    covers ``fallback_radius_km`` and no time budget is applied.

    Each result: ``{"lat", "lon", "sqm", "drive_min"}`` with road-snapped coords.
    Returns ``[]`` (never raises) when nothing qualifies.
    """
    backend = backend or OSRMBackend()

    # Search radius: how far you could possibly get within the budget, else fallback.
    radius_km = (max_drive_min / 60.0 * prune_speed_kmh) if max_drive_min else fallback_radius_km

    bounds = bbox_around(start, radius_km)
    win = read_sky_window(geotiff, bounds, zp=zp)

    # Edge case: start already dark enough -> return it immediately.
    start_sqm = win.sqm_at(start)
    if start_sqm is not None and start_sqm >= sqm_threshold:
        return [{"lat": round(start[0], 5), "lon": round(start[1], 5),
                 "sqm": round(start_sqm, 2), "drive_min": 0}]

    cands = candidate_grid(win, start, radius_km, step_km, sqm_threshold)

    # Prune by straight-line distance: road time can't beat straight-line time,
    # so anything already over budget as the crow flies can't make it.
    if max_drive_min:
        max_km = max_drive_min / 60.0 * prune_speed_kmh
        cands = [c for c in cands if haversine_km(start, (c[0], c[1])) <= max_km]

    reps = cluster_reps(cands, eps_km=cluster_eps_km, min_samples=cluster_min_samples)
    if not reps:
        return []

    results = backend.drive_times(start, [(c[0], c[1]) for c in reps])

    out: list[dict] = []
    for cand, route in zip(reps, results):
        if route.drive_min is None:                       # unreachable
            continue
        if route.snap_distance_m is not None and route.snap_distance_m > road_access_max_m:
            continue                                      # snapped too far from a road
        if max_drive_min and route.drive_min > max_drive_min:
            continue                                      # over the time budget
        lat, lon = route.snapped
        out.append({"lat": round(lat, 5), "lon": round(lon, 5),
                    "sqm": round(cand[2], 2), "drive_min": round(route.drive_min)})

    return sorted(out, key=lambda x: x["drive_min"])
