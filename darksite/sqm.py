"""Sky-brightness sampling and the luminance -> SQM conversion.

Darkness convention (critical — easy to get backwards):
    SQM in mag/arcsec** runs **higher = darker**.
    Pristine ~ 22.0, dark rural ~ 21.7, suburb ~ 19, city ~ 18.
    A spot qualifies when ``sqm >= threshold`` (a floor, not a ceiling).

The raster (Falchi World Atlas 2015) stores *artificial* zenith brightness
in mcd/m**. The conversion adds the natural-sky background and turns
luminance into magnitudes:

    L_cd  = (artificial_mcd + NATURAL_OFFSET_MCD) / 1000
    SQM   = -2.5 * log10(L_cd) + ZP

``NATURAL_OFFSET_MCD`` is the +0.171168465 mcd/m** offset lightpollutionmap.info
applies for the natural background. ``ZP = 2.5*log10(108000) ~= 12.583`` follows
from the standard L(cd/m**) = 108000 * 10**(-0.4*SQM) relation. Both are
theory-derived defaults; ``calibrate`` lets you nudge ``ZP`` to match known points.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import rasterio
from rasterio.windows import Window, from_bounds

from .geo import LatLon

NATURAL_OFFSET_MCD = 0.171168465
ZP = 2.5 * np.log10(108000.0)  # ~= 12.5834


def mcd_to_sqm(mcd: float | np.ndarray, zp: float = ZP) -> float | np.ndarray:
    """Convert artificial brightness (mcd/m**) to SQM (mag/arcsec**)."""
    lum_cd = (np.asarray(mcd, dtype="float64") + NATURAL_OFFSET_MCD) / 1000.0
    lum_cd = np.clip(lum_cd, 1e-12, None)  # guard log10 of non-positive values
    return -2.5 * np.log10(lum_cd) + zp


@dataclass
class SkyWindow:
    """A raster window read once into memory for fast repeated sampling.

    Reading the full ~0.8 GB band on every point lookup is fatal for a grid
    scan, so we read a single bounding-box window up front and sample it in
    memory. Sampling returns SQM directly.
    """

    data: np.ndarray  # 2D array of artificial brightness (mcd/m**)
    transform: rasterio.Affine
    nodata: float | None
    zp: float = ZP

    def sqm_at(self, point: LatLon) -> float | None:
        """SQM at ``(lat, lon)``; ``None`` if outside the window or nodata."""
        lat, lon = point
        # ~row, col = inverse affine (transform maps col,row -> lon,lat)
        col, row = (~self.transform) * (lon, lat)
        row, col = int(row), int(col)
        if not (0 <= row < self.data.shape[0] and 0 <= col < self.data.shape[1]):
            return None
        mcd = float(self.data[row, col])
        if self.nodata is not None and mcd == self.nodata:
            return None
        return float(mcd_to_sqm(mcd, self.zp))


def read_sky_window(geotiff: str, bounds: tuple[float, float, float, float],
                    zp: float = ZP) -> SkyWindow:
    """Read the raster window covering ``bounds`` = (min_lon, min_lat, max_lon, max_lat)."""
    with rasterio.open(geotiff) as ds:
        window = from_bounds(*bounds, transform=ds.transform)
        # Round outward so the whole bbox is covered, and clamp to the raster.
        window = window.round_offsets("floor").round_lengths("ceil")
        window = window.intersection(Window(0, 0, ds.width, ds.height))
        data = ds.read(1, window=window)
        transform = ds.window_transform(window)
        nodata = ds.nodata
    return SkyWindow(data=data, transform=transform, nodata=nodata, zp=zp)


def calibrate(geotiff: str, references: list[tuple[LatLon, float]]) -> dict:
    """Compare computed SQM to known reference points and suggest a ZP offset.

    ``references`` is ``[((lat, lon), known_sqm), ...]``. Returns the per-point
    error and the mean residual you would add to ``ZP`` to best match them.
    """
    results = []
    for (lat, lon), known in references:
        win = read_sky_window(geotiff, (lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01))
        got = win.sqm_at((lat, lon))
        results.append({"point": (lat, lon), "known": known, "computed": got,
                        "error": None if got is None else round(got - known, 3)})
    errs = [r["error"] for r in results if r["error"] is not None]
    suggested = -float(np.mean(errs)) if errs else 0.0
    return {"points": results, "suggested_zp_offset": round(suggested, 4),
            "suggested_zp": round(ZP + suggested, 4)}
