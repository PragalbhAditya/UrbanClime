"""Daylight in rooms, calculated by Radiance: at one moment, or for every working hour of a year."""

import json
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import shapely
from shapely.geometry.base import BaseGeometry

from app.scene import Building, Room, Scene, Storey, edges, stretches
from app.weather import Weather, read_epw
from worker.engines import radiance, tables
from worker.engines.radiance import tool
from worker.engines.shade import (
    FRAME_M,
    Cells,
    Surface,
    TooFine,
    ceiling_height,
    floors,
    interiors,
    level,
    neighbours,
    placed,
)
from worker.engines.solar import sun_positions

NAME = "Radiance"
LUMENS = 179  # Radiance's own factor from its units to light
SKY_LUMENS, SUN_LUMENS = 203, 208  # gensky alone uses these on the way in, so its light must be scaled back
MOST_POINTS = 20_000
EYE_M = 1.2

# Bounces, and rays sent from each point
QUALITY = {"quick": (4, 2048), "standard": (6, 8192), "fine": (8, 32_768)}

ASSUMPTIONS = [
    "Rooms are empty and glass is clean. Doors are closed and blinds are open.",
    f"Window frames are {FRAME_M * 100:.0f} cm wide. Windows without a frame are all glass.",
    "The ground is flat. Nearby buildings, walls and roofs outside reflect the same share of light.",
    "Colours are neutral: the share of light reflected is what was entered, not measured on your materials.",
]
YEAR_ASSUMPTIONS = [
    "The sky of each hour comes from the weather file, by the Perez model. The sun is placed exactly.",
    "Blinds stay open, so these are not LM-83 certificates: that method closes blinds when the sun comes in.",
]


@dataclass
class Study:
    data: dict
    scene: Scene
    thickness: dict[str, float]
    rooms: list[tuple[Building, Storey, float, Room]]
    clear: list[BaseGeometry]  # floors, in the building's axes
    grids: list[Surface]
    weather: Weather | None

    @property
    def asked(self) -> dict:
        return self.data["parameters"]

    @classmethod
    def load(cls, folder: Path) -> "Study":
        data = json.loads((folder / "input.json").read_text())
        scene = Scene.model_validate(data["scene"])
        thickness = {
            k: sum(layer["thickness_m"] for layer in c["layers"]) for k, c in data["constructions"].items()
        }
        asked = data["parameters"]
        cells = Cells(asked["cell_m"], MOST_POINTS * 4)
        rooms, clear, grids = [], [], []
        for building in scene.buildings:
            for storey, low in floors(building):
                wanted = [room for room in storey.rooms if room.id in asked["room_ids"]]
                if not wanted:
                    continue
                inside = interiors(storey, thickness)
                for room in wanted:
                    grid = None
                    if not inside[room.id].is_empty:
                        name = f"{room.name}, {storey.name}"
                        z = low + asked["plane_m"]
                        grid = level(
                            f"{room.id}@plane",
                            "workplane",
                            room.id,
                            name,
                            inside[room.id],
                            z,
                            cells,
                            building,
                        )
                    if grid is not None:
                        rooms.append((building, storey, low, room))
                        clear.append(inside[room.id])
                        grids.append(grid)
        file = folder / "weather.epw"
        weather = read_epw(file.read_text(errors="replace")) if asked["mode"] == "year" else None
        return cls(data, scene, thickness, rooms, clear, grids, weather)

    def sun(self) -> tuple[float, float]:
        """Its height and compass direction at the moment asked for."""
        when = datetime.fromisoformat(f"{self.asked['date']}T{self.asked['time']}")
        at = pd.DatetimeIndex([when.replace(tzinfo=ZoneInfo(self.data["time_zone"]))])
        found = sun_positions(at, self.scene.origin.latitude, self.scene.origin.longitude)
        return float(found.altitude.iloc[0]), float(found.azimuth.iloc[0])

    @property
    def year(self) -> Weather:
        if self.weather is None:
            raise ValueError("this study has no weather")
        return self.weather

    def write(self, folder: Path, name: str, shading: bool = True) -> str:
        studied = {room.id for _, _, _, room in self.rooms}
        text = radiance.write(self.data, self.scene, self.thickness, studied, shading)
        (folder / f"{name}.rad").write_text(text)
        return f"{name}.rad"


def validate(folder: Path) -> list[str]:
    try:
        study = Study.load(folder)
    except TooFine:
        return ["That is too fine for rooms this size. Choose a larger cell."]
    if not study.rooms:
        return ["Choose at least one room of this design."]
    if sum(int(grid.keep.sum()) for grid in study.grids) > MOST_POINTS:
        return ["That is too many points. Choose a larger cell or fewer rooms."]
    if any(
        study.asked["plane_m"] >= ceiling_height(building, storey, room, study.thickness)
        for building, storey, _, room in study.rooms
    ):
        return ["The height to measure at is above the ceiling."]
    if study.asked["mode"] == "moment" and study.sun()[0] <= 0:
        return ["The sun is down at that time. Choose a time during the day."]
    return []


def _lux(output: bytes, columns: int = 3) -> np.ndarray:
    values = np.array(output.split(), dtype=float).reshape(-1, columns)
    return values @ np.array([0.265, 0.670, 0.065]) * LUMENS


def _points(points: np.ndarray, towards=(0, 0, 1)) -> bytes:
    ways = np.broadcast_to(np.asarray(towards, float), points.shape)
    return "\n".join(" ".join(f"{n:.6f}" for n in row) for row in np.hstack([points, ways])).encode()


def _glow(strength: float = 1) -> str:
    colour = f"{strength:g} " * 3
    return f"\nskyfunc glow skyglow\n0\n0\n4 {colour}0\n\nskyglow source sky\n0\n0\n4 0 0 1 180\n"


def _cie_sky(folder: Path, altitude: float, azimuth: float, clear: bool) -> str:
    # gensky counts from south towards west; we count from north towards east.
    place = ["-ang", f"{min(altitude, 86.9):.4f}", f"{azimuth - 180:.4f}"]
    text = tool(["gensky", *place, "+s" if clear else "-c"], folder).decode()
    sun = re.compile(r"(?<=void light solar\n0\n0\n)3 (\S+) .*")
    if clear and not sun.search(text):
        raise radiance.RadianceFailed(f"gensky: {text[:500]}")
    text = sun.sub(lambda m: "3" + f" {float(m[1]) * SUN_LUMENS / LUMENS:g}" * 3, text)
    return text + _glow(SKY_LUMENS / LUMENS)


def _light(study: Study, folder: Path, octree: str, points: np.ndarray, towards=(0, 0, 1)) -> np.ndarray:
    bounces, rays = QUALITY[study.asked["quality"]]
    # No light cache (-aa 0): between the few points of a room it is off by several times near windows.
    settings = f"-ab {bounces} -ad {rays} -as 0 -aa 0 -lw {1 / rays:g} -dc 1 -dt 0 -dj 0.5 -ds 0.1"
    command = ["rtrace", "-h", "-I", "-n", str(radiance.processors()), *settings.split(), octree]
    return _lux(tool(command, folder, _points(points, towards)))


def _octree(folder: Path, name: str, files: list[str]) -> str:
    (folder / name).write_bytes(tool(["oconv", *files], folder))
    return name


def _moment(study: Study, folder: Path, progress: Callable[[float], None]) -> tuple[list[dict], list]:
    altitude, azimuth = study.sun()
    (folder / "sky.rad").write_text(_cie_sky(folder, altitude, azimuth, study.asked["sky"] == "clear"))
    open_sky = _octree(folder, "sky.oct", ["sky.rad"])
    outdoors = float(_light(study, folder, open_sky, np.array([[0.0, 0, 0]]))[0])
    versions = [("As designed", True)]
    if study.asked["without_shading"]:
        versions.append(("Without overhangs and fins", False))
    frames, values = [], []
    steps, done = len(versions) * len(study.grids), 0
    for number, (label, shading) in enumerate(versions):
        octree = _octree(
            folder, f"model{number}.oct", ["sky.rad", study.write(folder, f"model{number}", shading)]
        )
        light, rooms = [], []
        for index, grid in enumerate(study.grids):
            found = _light(study, folder, octree, grid.points())
            about = {
                **_about(study, index), "mean_lux": round(float(found.mean()), 1),
                "min_lux": round(float(found.min()), 1), "max_lux": round(float(found.max()), 1),
                "median_lux": round(float(np.median(found)), 1),
                "enough_percent": _share(found >= 300),
                "reach_m": _reach(study, index, found >= 300),
            }  # fmt: skip
            if study.asked["sky"] == "overcast":
                about["daylight_factor_mean"] = round(float(found.mean() / outdoors * 100), 3)
                about["daylight_factor_median"] = round(float(np.median(found) / outdoors * 100), 3)
            if study.asked["glare"]:
                about["glare_probability"] = _glare(study, index, folder, octree)
            light.append(found)
            rooms.append(about)
            done += 1
            progress(done / steps)
        frames.append({"label": label, "outdoor_lux": round(outdoors, 1), "rooms": rooms})
        values.append(light)
    return frames, values


def _about(study: Study, index: int) -> dict:
    building, storey, _, room = study.rooms[index]
    return {
        "room_id": room.id, "name": room.name, "storey": storey.name, "building": building.name,
        "area_m2": round(study.clear[index].area, 2),
    }  # fmt: skip


def _share(which: np.ndarray) -> float:
    return round(100 * float(which.mean()), 2)


def _outside_windows(study: Study, index: int):
    """Windows of a room that open to the outdoors: their middle on the plan, sill, height and area."""
    building, storey, _, room = study.rooms[index]
    beyond = stretches(storey)
    for wall, a, b in edges(room):
        along = np.subtract(b, a) / math.dist(a, b)
        for o in wall.openings:
            middle = o.offset_m + o.width_m / 2
            shared = any(s.room_id and s.start_m <= middle <= s.end_m for s in beyond[wall.id])
            glazed = study.data["constructions"][str(o.construction_id)]["kind"] == "glazing"
            if glazed and not shared:
                yield np.array(a) + along * middle, (np.array(a), np.array(b)), o


def _reach(study: Study, index: int, enough: np.ndarray) -> float | None:
    """How far from the nearest outside window's wall there is still enough light."""
    building = study.rooms[index][0]
    lines = [placed(building, shapely.LineString(line)) for _, line, _ in _outside_windows(study, index)]
    if not lines or not enough.any():
        return None
    points = shapely.points(study.grids[index].points()[enough][:, :2])
    return round(float(np.min([shapely.distance(points, line) for line in lines], axis=0).max()), 2)


def viewpoint(study: Study, index: int) -> tuple[np.ndarray, np.ndarray] | None:
    """The eye of someone in the middle of a room, and the way they look: at its largest outside window."""
    windows = sorted(_outside_windows(study, index), key=lambda w: -w[2].width_m * w[2].height_m)
    if not windows:
        return None
    building, _, low, _ = study.rooms[index]
    ((x, y),) = placed(building, study.clear[index].representative_point()).coords
    ((window_x, window_y),) = placed(building, shapely.Point(windows[0][0])).coords
    eye = np.array([x, y, low + EYE_M])
    ahead = np.array([window_x - x, window_y - y, 0])
    return eye, ahead / np.linalg.norm(ahead)


def _glare(study: Study, index: int, folder: Path, octree: str) -> float | None:
    """Daylight glare probability from there."""
    found = viewpoint(study, index)
    if found is None:
        return None
    eye, ahead = found
    at_eye = _light(study, folder, octree, eye[None], ahead)[0]
    view = ["-vta", "-vp", *map(str, eye), "-vd", *map(str, ahead), *"-vu 0 0 1 -vh 180 -vv 180".split()]
    settings = "-ab 3 -ad 1024 -as 256 -aa 0.15 -ar 64 -lw 0.001 -ps 2 -pt 0.05 -x 800 -y 800"
    picture = tool(["rpict", *view, *settings.split(), octree], folder)
    (folder / "view.hdr").write_bytes(picture)
    said = tool(["evalglare", "-i", f"{at_eye:.2f}", "view.hdr"], folder).decode()
    answer = re.search(r"dgp,[^:]*:\s*([\d.]+)", said)
    if answer is None:
        raise radiance.RadianceFailed(f"evalglare: {said[:500]}")
    return round(float(answer[1]), 4)


def measures(light: np.ndarray, sun: np.ndarray) -> dict[str, np.ndarray]:
    """One value for each point from its light in every occupied hour, in lux."""
    return {
        "daylight_autonomy": 100 * (light >= 300).mean(axis=1),
        "useful_daylight": 100 * ((light >= 300) & (light <= 3000)).mean(axis=1),
        "sunlight_hours": (sun > 1000).sum(axis=1).astype(float),
    }


def _wea(weather: Weather, hours: list[int]) -> str:
    """Radiance's own weather format, for the hours wanted, on the weather file's clock."""
    head = (
        f"place site\nlatitude {weather.latitude}\nlongitude {-weather.longitude}\n"
        f"time_zone {-15 * weather.zone_h:g}\nsite_elevation {weather.elevation_m}\n"
        "weather_data_file_units 1\n"
    )
    first = datetime(2025, 1, 1)
    rows = []
    for hour in hours:
        at = first + timedelta(hours=hour)
        light = f"{weather['direct_w_m2'][hour]:.2f} {weather['diffuse_w_m2'][hour]:.2f}"
        rows.append(f"{at.month} {at.day} {at.hour + 0.5} {light}")
    return head + "\n".join(rows) + "\n"


def occupied(study: Study) -> list[int]:
    """The rows of the weather file whose middle falls in the working day on the site's own clocks."""
    zone = ZoneInfo(study.data["time_zone"])
    first, last = study.asked["occupied_from"], study.asked["occupied_to"]
    local = [at.astimezone(zone) for at in study.year.middles()]
    return [n for n, at in enumerate(local) if first <= at.hour + at.minute / 60 < last]


RECEIVER = """#@rfluxmtx h=u u=Y
void glow ground_glow
0
0
4 1 1 1 0

ground_glow source ground_source
0
0
4 0 0 -1 180

#@rfluxmtx h=r1 u=Y
void glow sky_glow
0
0
4 1 1 1 0

sky_glow source sky_source
0
0
4 0 0 1 180
"""


def whole_year(
    study: Study, points: np.ndarray, folder: Path, hours: list[int], progress: Callable[[float], None]
) -> tuple[np.ndarray, np.ndarray]:
    """Light at each point in each hour, and the part of it straight from the sun, in lux.

    Each point sees 145 patches of sky, each with its own share of light, worked out once. Every hour's sky is
    then those patches with that hour's brightness. The sun is far smaller than a patch, so its direct light
    is taken out of the patches and calculated again with the sun in its exact place.
    """
    bounces, rays = QUALITY[study.asked["quality"]]
    model = study.write(folder, "year")
    (folder / "receiver.rad").write_text(RECEIVER)
    (folder / "hours.wea").write_text(_wea(study.year, hours))
    given = _points(points)
    count = str(radiance.processors())

    def patches(bounce: int) -> np.ndarray:
        settings = f"-ab {bounce} -ad {rays} -lw {1 / rays:g} -n {count} -faf -h -I+ -y {len(points)}"
        out = tool(["rfluxmtx", *settings.split(), "-", "receiver.rad", model], folder, given)
        return np.frombuffer(out, np.float32).reshape(len(points), -1, 3) @ np.array([0.265, 0.670, 0.065])

    def sky(*which: str) -> np.ndarray:
        command = ["gendaymtx", "-m", "1", "-of", "-h", "-c", "1", "1", "1", "-g", "0", "0", "0", *which]
        out = tool([*command, "hours.wea"], folder)
        return np.frombuffer(out, np.float32).reshape(-1, len(hours), 3)[:, :, 1]

    every = patches(bounces)
    progress(0.5)
    straight = patches(1)
    progress(0.7)
    sunny = sky("-d")
    light = every @ (sky("-s") + sunny) - straight @ sunny

    tool("gendaymtx -m 1 -n -D suns.rad -M suns.mod hours.wea".split(), folder)
    # Each sun is named after its minute in the year.
    names = (folder / "suns.mod").read_text().split()
    sun = np.zeros_like(light)
    if names:
        octree = _octree(folder, "suns.oct", ["suns.rad", model])
        settings = f"-I+ -V+ -ab 0 -dc 1 -dt 0 -dj 0 -h -faf -n {count} -y {len(points)}"
        out = tool(["rcontrib", *settings.split(), "-M", "suns.mod", octree], folder, given)
        found = np.frombuffer(out, np.float32).reshape(len(points), len(names), 3)[:, :, 1]
        where = {hour: n for n, hour in enumerate(hours)}
        for column, name in enumerate(names):
            minute = int(name.removeprefix("solar"))
            sun[:, where[minute // 60]] = found[:, column]
    progress(0.95)
    return np.maximum(light + sun, 0) * LUMENS, sun * LUMENS


def one_hour(study: Study, points: np.ndarray, folder: Path, hour: int) -> np.ndarray:
    """The same hour with its sky drawn exactly. Only used to check `whole_year`."""
    weather = study.year
    at = pd.DatetimeIndex([weather.middles()[hour]])
    sun = sun_positions(at, weather.latitude, weather.longitude)
    altitude, azimuth = float(sun.altitude.iloc[0]), float(sun.azimuth.iloc[0])
    power = ["-W", str(weather["direct_w_m2"][hour]), str(weather["diffuse_w_m2"][hour])]
    sky = tool(["gendaylit", "-ang", str(altitude), str(azimuth - 180), *power], folder)
    (folder / "hour.rad").write_text(sky.decode() + _glow())
    octree = _octree(folder, "hour.oct", ["hour.rad", study.write(folder, "alone")])
    return _light(study, folder, octree, points)


MAPS = {
    "daylight_autonomy": ("surfaces.json", "%"),
    "useful_daylight": ("useful_daylight.json", "%"),
    "sunlight_hours": ("sunlight_hours.json", "h"),
}


def run(folder: Path, out: Path, progress: Callable[[float], None]) -> dict:
    study = Study.load(folder)
    _, _, warnings = neighbours(study.data["neighbours"])
    for index, (_, _, _, room) in enumerate(study.rooms):
        if not list(_outside_windows(study, index)):
            warnings.append(f"{room.name} has no window to the outside.")
    if study.asked["mode"] == "moment":
        frames, values = _moment(study, folder, progress)
        maps = {"daylight_illuminance": ("surfaces.json", "lx")}
        by_map = {"daylight_illuminance": values}
        extra = {}
        if study.asked["sky"] == "clear":
            sky = "The sky is the CIE clear sky with sun, without clouds or this place's real haze."
        else:
            sky = "The sky is the CIE overcast sky. The daylight factor is the share of outdoor light."
        assumptions = [*ASSUMPTIONS, sky]
    else:
        hours = occupied(study)
        light, sun = whole_year(
            study, np.concatenate([g.points() for g in study.grids]), folder, hours, progress
        )
        ends = np.cumsum([int(g.keep.sum()) for g in study.grids])[:-1]
        found = measures(light, sun)
        by_map = {name: [np.split(value, ends)] for name, value in found.items()}
        maps = MAPS
        rooms = []
        for index, lux in enumerate(np.split(light, ends)):
            autonomy, useful, sunlit = (by_map[name][0][index] for name in MAPS)
            rooms.append({
                **_about(study, index),
                "sda_percent": _share(autonomy >= 50), "ase_percent": _share(sunlit > 250),
                "autonomy_mean": round(float(autonomy.mean()), 1),
                "useful_mean": round(float(useful.mean()), 1),
                "too_dark_mean": _share(lux < 100), "too_bright_mean": _share(lux > 3000),
                "mean_lux": round(float(lux.mean()), 1), "reach_m": _reach(study, index, autonomy >= 50),
            })  # fmt: skip
        frames = [{"label": "Year", "rooms": rooms}]
        assumptions = [*ASSUMPTIONS, *YEAR_ASSUMPTIONS]
        extra = {"occupied_hours": len(hours), "weather": study.data["weather"]["name"]}

    for variable, (file, unit) in maps.items():
        result = {
            "variable": variable, "unit": unit, "period": study.asked["mode"],
            "frames": [f["label"] for f in frames],
            "surfaces": [
                {**grid.describe(), "values": [grid.grid(frame[index], 1) for frame in by_map[variable]]}
                for index, grid in enumerate(study.grids)
            ],
        }  # fmt: skip
        (out / file).write_text(json.dumps(result, separators=(",", ":")))
    columns = [(v, n, f"{v} ({maps[v][1]}), {f['label']}") for v in maps for n, f in enumerate(frames)]
    tables.write(
        out / "daylight.csv",
        ["room", "x_m", "y_m", "z_m", *(title for _, _, title in columns)],
        (
            [
                study.rooms[index][3].name,
                *np.round(point, 3).tolist(),
                *(round(float(by_map[v][frame][index][n]), 1) for v, frame, _ in columns),
            ]
            for index, grid in enumerate(study.grids)
            for n, point in enumerate(grid.points())
        ),
    )
    return {
        "engine": NAME, "engine_version": radiance.VERSION, "validation": "benchmarked",
        "outputs": [*(file for file, _ in maps.values()), "daylight.csv"],
        "warnings": warnings, "assumptions": assumptions,
        "summary": {
            "frames": frames, "points": int(sum(g.keep.sum() for g in study.grids)),
            "maps": [{"file": file, "variable": v} for v, (file, _) in maps.items()], **extra,
        },
    }  # fmt: skip
