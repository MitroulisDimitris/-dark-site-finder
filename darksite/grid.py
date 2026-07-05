"""Candidate generation: grid scan + DBSCAN clustering.

A ``Candidate`` is ``(lat, lon, sqm)``.
"""

from __future__ import annotations

import numpy as np
from sklearn.cluster import DBSCAN

from .geo import LatLon
from .sqm import SkyWindow

Candidate = tuple[float, float, float]  # (lat, lon, sqm)

# Rough km-per-degree at mid latitudes; longitude shrinks with latitude.
KM_PER_DEG_LAT = 111.0


def _deg_steps(lat: float, step_km: float) -> tuple[float, float]:
    dlat = step_km / KM_PER_DEG_LAT
    dlon = step_km / (KM_PER_DEG_LAT * np.cos(np.radians(lat)))
    return dlat, dlon


def bbox_around(start: LatLon, radius_km: float) -> tuple[float, float, float, float]:
    """Bounding box (min_lon, min_lat, max_lon, max_lat) for a radius around start."""
    lat, lon = start
    dlat = radius_km / KM_PER_DEG_LAT
    dlon = radius_km / (KM_PER_DEG_LAT * np.cos(np.radians(lat)))
    return (lon - dlon, lat - dlat, lon + dlon, lat + dlat)


def candidate_grid(win: SkyWindow, start: LatLon, radius_km: float,
                   step_km: float, sqm_threshold: float) -> list[Candidate]:
    """Sample SQM on a grid around ``start``; keep points with ``sqm >= threshold``.

    Note the direction: this is a darkness **floor**. Higher SQM = darker, so
    we keep the *darkest* sites, not the brightest.
    """
    lat0, lon0 = start
    dlat, dlon = _deg_steps(lat0, step_km)
    n_lat = int(radius_km / (dlat * KM_PER_DEG_LAT)) + 1
    n_lon = int(radius_km / (dlon * KM_PER_DEG_LAT * np.cos(np.radians(lat0)))) + 1

    out: list[Candidate] = []
    for i in range(-n_lat, n_lat + 1):
        lat = lat0 + i * dlat
        for j in range(-n_lon, n_lon + 1):
            lon = lon0 + j * dlon
            sqm = win.sqm_at((lat, lon))
            if sqm is not None and sqm >= sqm_threshold:
                out.append((lat, lon, sqm))
    return out


def cluster_reps(points: list[Candidate], eps_km: float = 2.5,
                 min_samples: int = 3) -> list[Candidate]:
    """Collapse each dark blob to its single darkest representative.

    DBSCAN groups adjacent dark pixels so we don't route to 50 points of the
    same area. ``eps`` is expressed in km and converted to degrees. Noise
    points (label -1) that survive DBSCAN are each kept on their own, since a
    lone dark pixel can still be a valid isolated site.
    """
    if not points:
        return []

    eps_deg = eps_km / KM_PER_DEG_LAT
    coords = np.array([[p[0], p[1]] for p in points])
    labels = DBSCAN(eps=eps_deg, min_samples=min_samples).fit_predict(coords)

    reps: list[Candidate] = []
    for label in set(labels):
        members = [points[i] for i in range(len(points)) if labels[i] == label]
        if label == -1:
            # Noise: keep each isolated point as its own representative.
            reps.extend(members)
        else:
            reps.append(max(members, key=lambda p: p[2]))  # darkest (max SQM)
    return reps
