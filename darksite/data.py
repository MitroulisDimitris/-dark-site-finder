"""Fetch and cache the Falchi World Atlas 2015 light-pollution GeoTIFF.

Source: GFZ Data Services, DOI 10.5880/GFZ.1.4.2016.001 (Falchi et al. 2016),
distributed as ``World_Atlas_2015.zip`` (~653 MB; ~2.9 GB extracted GeoTIFF of
artificial zenith brightness in mcd/m**). Licensed CC BY-NC 4.0 — non-commercial.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import requests

ZIP_URL = "https://datapub.gfz.de/download/10.5880.GFZ.1.4.2016.001/World_Atlas_2015.zip"
DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _download(url: str, dest: Path, chunk: int = 1 << 20) -> None:
    """Stream ``url`` to ``dest`` with progress, atomically via a .part file."""
    part = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        done = 0
        with open(part, "wb") as f:
            for block in r.iter_content(chunk_size=chunk):
                f.write(block)
                done += len(block)
                if total:
                    pct = done / total * 100
                    print(f"\r  downloading… {done >> 20} / {total >> 20} MiB "
                          f"({pct:4.1f}%)", end="", flush=True)
        print()
    part.replace(dest)


def ensure_geotiff(data_dir: Path | str = DEFAULT_DATA_DIR,
                   force: bool = False) -> Path:
    """Return a local path to the World Atlas GeoTIFF, downloading it if absent.

    Downloads and extracts the zip on first use, then caches. Subsequent calls
    return the cached ``.tif`` immediately. Set ``force=True`` to re-download.
    """
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    if not force:
        existing = sorted(data_dir.glob("*.tif"))
        if existing:
            return existing[0]

    zip_path = data_dir / "World_Atlas_2015.zip"
    if force or not zip_path.exists():
        print(f"Fetching World Atlas 2015 (~653 MB) from GFZ Data Services…")
        _download(ZIP_URL, zip_path)

    print("Extracting GeoTIFF…")
    with zipfile.ZipFile(zip_path) as zf:
        tif_names = [n for n in zf.namelist() if n.lower().endswith(".tif")]
        if not tif_names:
            raise RuntimeError(f"No .tif found inside {zip_path.name}: {zf.namelist()}")
        # Extract the (largest) GeoTIFF, flattening any archive subdirectory.
        target_name = max(tif_names, key=lambda n: zf.getinfo(n).file_size)
        out_path = data_dir / Path(target_name).name
        with zf.open(target_name) as src, open(out_path, "wb") as dst:
            while block := src.read(1 << 20):
                dst.write(block)

    print(f"Ready: {out_path}")
    return out_path
