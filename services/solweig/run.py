"""Runs SOLWEIG on files: python run.py <folder>

This file and folder are under the GNU General Public License, version 3, like SOLWEIG itself (see LICENSE).
Nothing else in this repository imports it. Others start it as a program and exchange files with it.

Reads  asked.json   cell_m, latitude, longitude, zone_h, light_through, and hours: a list of weather by the hour
       grids.npz    dsm (m), canopy and trunks (m above the ground), land_cover, albedo, emissivity, and dem (m) if
                    the ground isn't flat. Row 0 is the north.
Writes results.npz  tmrt, utci (°C), shadow (1 in the sun, 0 in the shade), kdown (W/m²): one grid for every hour
Prints "progress <share>" as it goes, and "version <number>" when it is done.
"""

import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import numpy as np
import rasterio
import solweig

OUTPUTS = ("tmrt", "utci", "shadow", "kdown")


def use_own_grids() -> None:
    """SOLWEIG says that a surface's own albedo and emissivity are used if it has them, but 0.1.0b106 takes them from
    its table whenever there is a land cover grid. This does what it says."""
    table = solweig.SurfaceData.get_land_cover_properties

    def properties(self, params=None):
        albedo, emissivity, *rest = table(self, params)
        own = albedo if self.albedo is None else self.albedo, emissivity if self.emissivity is None else self.emissivity
        return *own, *rest

    solweig.SurfaceData.get_land_cover_properties = properties


def main(folder: Path) -> None:
    solweig.disable_gpu()  # the same answer on every computer
    use_own_grids()
    asked = json.loads((folder / "asked.json").read_text())
    with np.load(folder / "grids.npz") as grids:
        given = {name: grids[name] for name in grids.files}
    ground = given.get("dem", np.zeros_like(given["dsm"]))
    surface = solweig.SurfaceData.prepare(
        dsm=given["dsm"], dem=ground, cdsm=given["canopy"], tdsm=given["trunks"], land_cover=given["land_cover"],
        pixel_size=asked["cell_m"], smooth_quantized_dem=False,
    )  # fmt: skip
    surface.albedo, surface.emissivity = given["albedo"], given["emissivity"]
    print("progress 0.4", flush=True)
    weather = [
        solweig.Weather(
            datetime=datetime.fromisoformat(hour["ends"]), ta=hour["air_c"], rh=hour["humidity"], ws=hour["wind_m_s"],
            pressure=hour["pressure_hpa"], global_rad=hour["global_w_m2"],
            measured_direct_rad=hour["direct_w_m2"], measured_diffuse_rad=hour["diffuse_w_m2"],
        )
        for hour in asked["hours"]
    ]  # fmt: skip
    physics = solweig.load_physics()
    physics.Tree_settings.Value.Transmissivity = asked["light_through"]
    with tempfile.TemporaryDirectory(dir=folder) as work:
        solweig.calculate(
            surface, weather, solweig.Location(asked["latitude"], asked["longitude"], utc_offset=asked["zone_h"]),
            output_dir=work, outputs=list(OUTPUTS), physics=physics,
            conifer=True,  # leaves stay on all year; its own dates for leaves are for Sweden
            progress_callback=lambda done, all: print(f"progress {0.4 + 0.5 * done / all:.3f}", flush=True),
        )  # fmt: skip
        found = {}
        for name in OUTPUTS:
            files = sorted(Path(work, name).glob("*.tif"))
            if len(files) != len(weather):
                raise SystemExit(f"{len(files)} of {len(weather)} hours of {name} were written")
            found[name] = np.stack([_read(file) for file in files])
    np.savez(folder / "results.npz", **found)
    print(f"version {solweig.__version__}", flush=True)


def _read(file: Path) -> np.ndarray:
    with rasterio.open(file) as raster:
        return raster.read(1)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
