"""Routing backends.

The pipeline needs three things per candidate — drive time, the road-snapped
coordinate, and a reachability signal — and OSRM's ``table`` service returns
all three in a single request. Everything is defined behind the ``Backend``
protocol so a Google Routes backend can drop in later with the same signature.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import requests

from .geo import LatLon, from_osrm, osrm_coord_string

PUBLIC_OSRM = "http://router.project-osrm.org"

# OSRM's public demo server runs ~20-30% high on absolute time (conservative
# fixed speeds, underestimates fast national roads). Ranking is unaffected;
# multiply durations by this before a hard time-budget comparison.
DEFAULT_BUDGET_SCALE = 0.78


@dataclass
class RouteResult:
    """One origin->candidate routing outcome."""

    drive_min: float | None       # None = no drivable route
    snapped: LatLon | None        # road-snapped (lat, lon)
    snap_distance_m: float | None  # how far the candidate was from a road


class Backend(Protocol):
    def drive_times(self, start: LatLon, dests: list[LatLon]) -> list[RouteResult]:
        ...


@dataclass
class OSRMBackend:
    base_url: str = PUBLIC_OSRM
    budget_scale: float = DEFAULT_BUDGET_SCALE
    timeout: float = 30.0

    def drive_times(self, start: LatLon, dests: list[LatLon]) -> list[RouteResult]:
        """One ``table`` call: origin 0 -> all destinations.

        Returns one :class:`RouteResult` per destination, in order. Durations
        are already scaled by ``budget_scale``.
        """
        if not dests:
            return []

        coords = osrm_coord_string([start] + dests)
        url = f"{self.base_url}/table/v1/driving/{coords}"
        params = {"sources": "0", "annotations": "duration,distance"}
        resp = requests.get(url, params=params, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != "Ok":
            raise RuntimeError(f"OSRM error: {data.get('code')} {data.get('message', '')}")

        durations = data["durations"][0][1:]      # seconds; None = unreachable
        destinations = data["destinations"][1:]   # snapped {location:[lon,lat], distance}

        results: list[RouteResult] = []
        for dur, dest in zip(durations, destinations):
            if dur is None:
                results.append(RouteResult(None, None, None))
                continue
            snapped = from_osrm(dest["location"])
            results.append(RouteResult(
                drive_min=(dur / 60.0) * self.budget_scale,
                snapped=snapped,
                snap_distance_m=dest.get("distance"),
            ))
        return results
