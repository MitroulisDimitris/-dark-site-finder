"""Geographic helpers.

The #1 source of silent bugs in this project is coordinate order:
OSRM speaks ``lon,lat`` while Google and humans use ``lat,lat``. Every
conversion goes through :func:`to_osrm` so there is exactly one place to
get it right (and one place to test).
"""

from __future__ import annotations

from math import asin, cos, radians, sin, sqrt

EARTH_RADIUS_KM = 6371.0

# A ``LatLon`` is always (latitude, longitude) — the human/Google order.
LatLon = tuple[float, float]


def to_osrm(point: LatLon) -> str:
    """Format a ``(lat, lon)`` point as OSRM's ``"lon,lat"`` string."""
    lat, lon = point
    return f"{lon},{lat}"


def from_osrm(location: list[float] | tuple[float, float]) -> LatLon:
    """Convert an OSRM ``[lon, lat]`` location back to ``(lat, lon)``."""
    lon, lat = location
    return (lat, lon)


def osrm_coord_string(points: list[LatLon]) -> str:
    """Join points into OSRM's ``lon,lat;lon,lat;...`` path segment."""
    return ";".join(to_osrm(p) for p in points)


def haversine_km(a: LatLon, b: LatLon) -> float:
    """Great-circle distance between two ``(lat, lon)`` points, in km."""
    (la1, lo1), (la2, lo2) = a, b
    dlat, dlon = radians(la2 - la1), radians(lo2 - lo1)
    h = sin(dlat / 2) ** 2 + cos(radians(la1)) * cos(radians(la2)) * sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(h))
