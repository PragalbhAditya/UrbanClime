"""Raster IO: every layer is a Cloud-Optimised GeoTIFF with a sidecar JSON (source, date, version, params)."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import rasterio

from core.grid import Grid


def write_layer(path: Path, grid: Grid, data: np.ndarray, meta: dict, band_names: list[str] | None = None) -> Path:
    """Write (bands, ny, nx) or (ny, nx) float32 as COG + `<path>.json` sidecar. `meta` must hold data_source."""
    assert meta.get("data_source") in ("synthetic", "real"), "every layer needs a data_source tag"
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(data, dtype=np.float32)
    if arr.ndim == 2:
        arr = arr[None]
    profile = dict(driver="COG", width=grid.nx, height=grid.ny, count=arr.shape[0], dtype="float32",
                   crs=grid.crs, transform=grid.transform, nodata=np.nan, compress="deflate")
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(arr)
        if band_names:
            for i, n in enumerate(band_names, 1):
                dst.set_band_description(i, n)
    side = {**meta, "file": path.name, "grid": grid.to_dict(), "bands": band_names or [path.stem],
            "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    path.with_suffix(path.suffix + ".json").write_text(json.dumps(side, indent=2, default=str))
    return path


def read_layer(path: Path) -> tuple[np.ndarray, dict]:
    """Return (array (bands, ny, nx) float32, sidecar dict)."""
    path = Path(path)
    with rasterio.open(path) as src:
        arr = src.read().astype(np.float32)
    side_path = path.with_suffix(path.suffix + ".json")
    side = json.loads(side_path.read_text()) if side_path.exists() else {}
    return arr, side


def read_sidecar(path: Path) -> dict:
    p = Path(path)
    return json.loads(p.with_suffix(p.suffix + ".json").read_text())


def write_json(path: Path, obj) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, default=_json_default))
    return path


def _json_default(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)
