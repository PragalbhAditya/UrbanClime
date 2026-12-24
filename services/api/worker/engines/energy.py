"""Heat in rooms, calculated by EnergyPlus: every hour of a year, with each room as one thermal zone."""

import json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from app.scene import Scene
from app.weather import HOURS, Weather, read_epw
from worker.engines import energyplus, exposure, tables
from worker.engines.energyplus import ahead_minutes, closed_days, is_on
from worker.engines.shade import FRAME_M

NAME = "EnergyPlus"
MOST_ROOMS = 100

# Our name: file, unit and decimals
MAPS = {
    "operative_temperature": ("operative_temperature.json", "°C", 1),
    "zone_air_temperature": ("zone_air_temperature.json", "°C", 1),
    "zone_radiant_temperature": ("zone_radiant_temperature.json", "°C", 1),
    "relative_humidity": ("relative_humidity.json", "%", 0),
    "cooling_load": ("cooling_load.json", "W", 0),
    "heating_load": ("heating_load.json", "W", 0),
    "solar_gain": ("solar_gain.json", "W", 0),
    "internal_gain": ("internal_gain.json", "W", 0),
}

ASSUMPTIONS = [
    "Each room is one zone. Its air is taken as well mixed, so a result is an average, not a map.",
    "Heating and cooling always manage to reach their settings. Real machines may be too small.",
    "Electricity for heating and cooling uses one efficiency all year. Real machines do worse on hot days.",
    "Doors stay closed. Air moves between rooms only as heat through the walls, floors and doors.",
    f"Blinds close when more than {energyplus.BLIND_SUN_W_M2} W/m² of sun reaches their window.",
    "Rooms have no furniture, which would slow their warming a little.",
    f"Soil has the values in EnergyPlus's manual ({energyplus.SOIL['soil_conductivity']} W/mK), not measured "
    "on this site, and holds no ground water.",
]
BELOW = (
    "Walls below ground meet soil by a simple rule from ASHRAE 90.1: its resistance grows with depth, and "
    "its temperature follows the outdoor air three months late."
)


@dataclass
class Study:
    data: dict
    scene: Scene
    thickness: dict[str, float]
    weather: Weather
    weather_text: str

    @classmethod
    def load(cls, folder: Path) -> "Study":
        data = json.loads((folder / "input.json").read_text())
        thickness = {
            k: sum(layer["thickness_m"] for layer in c["layers"]) for k, c in data["constructions"].items()
        }
        text = (folder / "weather.epw").read_text(errors="replace")
        return cls(data, Scene.model_validate(data["scene"]), thickness, read_epw(text), text)


def validate(folder: Path) -> list[str]:
    study = Study.load(folder)
    rooms = [room for b in study.scene.buildings for storey in b.storeys for room in storey.rooms]
    if not rooms:
        return ["This design has no rooms yet."]
    if len(rooms) > MOST_ROOMS:
        return [f"This design has {len(rooms)} rooms. The limit is {MOST_ROOMS} for this study."]
    return [
        f"{room.name}: heating must start at a lower temperature than cooling."
        for room in rooms
        if room.hvac.heating_setpoint_c is not None
        and room.hvac.cooling_setpoint_c is not None
        and room.hvac.heating_setpoint_c >= room.hvac.cooling_setpoint_c
    ]


def _starts(study: Study) -> list[datetime]:
    """When each row begins, on the clock on the wall. Daylight saving time is left out."""
    ahead = timedelta(
        hours=study.weather.zone_h, minutes=ahead_minutes(study.data["time_zone"], study.weather)
    )
    clock = timezone(ahead)
    return [(at - timedelta(minutes=30)).astimezone(clock) for at in study.weather.middles()]


def in_use(study: Study, use: str, starts: list[datetime]) -> np.ndarray:
    """Whether the middle of each hour falls when this kind of room is in use."""
    hours = study.data["parameters"]["hours"][use]
    closed = [] if hours["every_day"] else closed_days(study.data["parameters"]["closed"])
    found = []
    for start in starts:
        middle = start + timedelta(minutes=30)
        found.append(
            is_on(tuple(hours["people"]), middle.hour * 60 + middle.minute)
            and middle.strftime("%A") not in closed
        )
    return np.array(found)


def run(folder: Path, out: Path, progress: Callable[[float], None]) -> dict:
    study = Study.load(folder)
    asked = study.data["parameters"]
    model, lit, warnings = energyplus.describe(
        study.data, study.scene, study.thickness, study.weather, lambda s: progress(0.4 * s)
    )
    exposure.save(lit, out / energyplus.SUNLIGHT)
    with tempfile.TemporaryDirectory() as work:
        Path(work, energyplus.SUNLIGHT).symlink_to((out / energyplus.SUNLIGHT).resolve())
        found, outdoors = energyplus.run(
            model, study.weather_text, Path(work), lambda s: progress(0.4 + 0.5 * s)
        )
        said = energyplus.messages(Path(work))
    found["internal_gain"] = found["people_gain"] + found["lighting"] + found["equipment"]
    (out / "model.epJSON").write_text(json.dumps(model, separators=(",", ":")))
    (out / "messages.txt").write_text(said)

    starts = _starts(study)
    zones = energyplus.zones(study.scene, study.thickness)
    about = [
        {"id": z.room.id, "name": z.room.name, "storey": z.storey.name, "building": z.building.name}
        for z in zones
    ]
    for variable, (file, unit, digits) in MAPS.items():
        values = np.round(found[variable], digits)
        (out / file).write_text(json.dumps({
            "variable": variable, "unit": unit, "period": "hour", "start": starts[0].isoformat(),
            "outdoors": np.round(outdoors, 1).tolist(),
            "rooms": [{**room, "values": values[:, n].tolist()} for n, room in enumerate(about)],
        }, separators=(",", ":")))  # fmt: skip
    tables.write(
        out / "hourly.csv",
        [
            "starts_at", "outdoor_air_c",
            *(f"{room['name']}, {room['storey']}: {v} ({MAPS[v][1]})" for room in about for v in MAPS),
        ],
        (
            [
                start.isoformat(timespec="minutes"), round(float(outdoors[hour]), 1),
                *(round(float(found[v][hour, n]), MAPS[v][2]) for n in range(len(about)) for v in MAPS),
            ]
            for hour, start in enumerate(starts)
        ),
    )  # fmt: skip

    rooms = []
    month = np.array([(datetime(2025, 1, 1) + timedelta(hours=n)).month for n in range(HOURS)])
    electric = found["cooling_load"] / asked["cooling_cop"] + found["heating_load"] / asked["heating_cop"]
    power = {
        "cooling_kwh": found["cooling_load"], "heating_kwh": found["heating_load"],
        "hvac_electricity_kwh": electric, "lighting_kwh": found["lighting"],
        "equipment_kwh": found["equipment"],
        "solar_kwh": found["solar_gain"],
    }  # fmt: skip
    for n, zone in enumerate(zones):
        feels = found["operative_temperature"][:, n]
        used = in_use(study, zone.room.use, starts)
        hot = feels > asked["too_hot_c"]
        rooms.append({
            "room_id": zone.room.id, "name": zone.room.name, "storey": zone.storey.name,
            "building": zone.building.name,
            "area_m2": round(zone.area_m2, 2), "volume_m3": round(zone.volume_m3, 2),
            "mean_c": round(float(feels.mean()), 1), "hottest_c": round(float(feels.max()), 1),
            "hottest_at": starts[int(feels.argmax())].isoformat(timespec="minutes"),
            "coldest_c": round(float(feels.min()), 1),
            "hot_hours": int(hot.sum()), "hours_in_use": int(used.sum()),
            "hot_hours_in_use": int((hot & used).sum()),
            **{name: round(float(watts[:, n].sum() / 1000), 1) for name, watts in power.items()},
            "peak_cooling_w": round(float(found["cooling_load"][:, n].max())),
            "peak_heating_w": round(float(found["heating_load"][:, n].max())),
        })  # fmt: skip
    months = [
        {
            "month": m, "outdoor_mean_c": round(float(outdoors[month == m].mean()), 1),
            **{name: round(float(watts[month == m].sum() / 1000), 1) for name, watts in power.items()},
        }
        for m in range(1, 13)
    ]  # fmt: skip
    used_kwh = float((electric + found["lighting"] + found["equipment"]).sum() / 1000)
    return {
        "engine": NAME, "engine_version": energyplus.VERSION, "validation": "benchmarked",
        "outputs": [
            *(file for file, _, _ in MAPS.values()),
            "hourly.csv", "model.epJSON", energyplus.SUNLIGHT, "messages.txt",
        ],
        "warnings": warnings, "assumptions": _assumptions(study, zones),
        "summary": {
            "rooms": rooms, "months": months, "weather": study.data["weather"]["name"],
            "electricity_kwh": round(used_kwh, 1),
            "electricity_kwh_m2": round(used_kwh / sum(z.area_m2 for z in zones), 2),
            "outdoor_max_c": round(float(outdoors.max()), 1),
            "maps": [{"file": file, "variable": v} for v, (file, _, _) in MAPS.items()],
        },
    }  # fmt: skip


def _assumptions(study: Study, zones: list[energyplus.Zone]) -> list[str]:
    asked = study.data["parameters"]
    said = list(ASSUMPTIONS)
    if asked["windows_ach"]:
        said.append(
            f"While a room is in use and warmer than {energyplus.WARM_C} °C, its windows open whenever it is "
            f"cooler outside, and bring in {asked['windows_ach']:g} air changes an hour. Wind and window "
            "size are not considered. Rooms with cooling keep them shut."
        )
    else:
        said.append("Windows stay closed all year.")
    if any(z.low + z.storey.height_m / 2 < 0 for z in zones):
        said.append(BELOW)
    if any(o.frame != "none" for z in zones for wall in z.room.walls for o in wall.openings):
        said.append(
            f"Window frames are {FRAME_M * 100:.0f} cm wide, and pass as much heat as is typical of "
            "their material, not your product."
        )
    return said
