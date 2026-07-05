"""Fast unit tests for the parts that don't need the 2.9 GB raster.

Run:  .venv/Scripts/python.exe -m pytest tests/ -q
or:   .venv/Scripts/python.exe tests/test_core.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from darksite.geo import from_osrm, haversine_km, osrm_coord_string, to_osrm
from darksite.grid import cluster_reps
from darksite.routing import OSRMBackend, RouteResult
from darksite.sqm import ZP, mcd_to_sqm


def test_coordinate_order_roundtrip():
    # Thessaloniki (lat, lon). OSRM must emit "lon,lat".
    point = (40.6401, 22.9444)
    assert to_osrm(point) == "22.9444,40.6401"
    assert from_osrm([22.9444, 40.6401]) == point
    assert osrm_coord_string([point, (40.31, 23.55)]) == "22.9444,40.6401;23.55,40.31"


def test_haversine_known_distance():
    # Thessaloniki -> ~40.31,23.55 is ~68 km straight line.
    d = haversine_km((40.6401, 22.9444), (40.31, 23.55))
    assert 60 < d < 75, d


def test_sqm_direction_and_calibration():
    # Higher SQM = darker => darker sites have LOWER artificial brightness.
    dark = mcd_to_sqm(0.05)   # near-pristine
    bright = mcd_to_sqm(50.0)  # city
    assert dark > bright, (dark, bright)
    # A pristine sky (~0 artificial) should land near the natural ~22 mag floor.
    pristine = mcd_to_sqm(0.0)
    assert 21.5 < pristine < 22.2, pristine
    assert abs(ZP - 12.583) < 0.01


def test_cluster_reps_keeps_darkest_per_blob():
    # Two tight blobs; representative must be the darkest (max SQM) of each.
    blob_a = [(40.10, 23.00, 21.3), (40.101, 23.001, 21.9), (40.102, 23.0, 21.5)]
    blob_b = [(40.50, 23.50, 21.6), (40.501, 23.501, 21.7), (40.5, 23.502, 21.4)]
    reps = cluster_reps(blob_a + blob_b, eps_km=2.5, min_samples=3)
    sqms = sorted(r[2] for r in reps)
    assert sqms == [21.7, 21.9], reps


def test_osrm_parsing_with_stubbed_response(monkeypatch):
    class FakeResp:
        def raise_for_status(self): ...
        def json(self):
            return {
                "code": "Ok",
                "durations": [[0, 3600, None]],  # 1h to A, no route to B
                "destinations": [
                    {"location": [22.9444, 40.6401], "distance": 5},
                    {"location": [23.55, 40.31], "distance": 120},
                    {"location": [23.93, 40.10], "distance": 2000},
                ],
            }

    monkeypatch.setattr("darksite.routing.requests.get", lambda *a, **k: FakeResp())
    be = OSRMBackend(budget_scale=0.78)
    results = be.drive_times((40.6401, 22.9444), [(40.31, 23.55), (40.10, 23.93)])
    assert len(results) == 2
    assert abs(results[0].drive_min - 60 * 0.78) < 1e-6   # scaled
    assert results[0].snapped == (40.31, 23.55)           # lon,lat -> lat,lon
    assert results[1] == RouteResult(None, None, None)     # unreachable


if __name__ == "__main__":
    import types

    class MP:  # minimal monkeypatch shim so the file runs without pytest
        def setattr(self, target, value):
            mod_attr, name = target.rsplit(".", 1)
            import importlib
            obj = importlib.import_module(mod_attr) if "." not in mod_attr else None
            if obj is None:
                parts = target.split(".")
                obj = importlib.import_module(parts[0])
                for p in parts[1:-1]:
                    obj = getattr(obj, p)
                name = parts[-1]
            setattr(obj, name, value)

    passed = 0
    for fn in [test_coordinate_order_roundtrip, test_haversine_known_distance,
               test_sqm_direction_and_calibration, test_cluster_reps_keeps_darkest_per_blob]:
        fn(); passed += 1; print(f"ok  {fn.__name__}")
    test_osrm_parsing_with_stubbed_response(MP()); passed += 1
    print(f"ok  test_osrm_parsing_with_stubbed_response")
    print(f"\n{passed} passed")
