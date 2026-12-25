"""A year of hourly weather, kept as an EPW file because every engine we use reads that format.

Each row is an average over one hour of the file's own clock, which is a whole number of hours from UTC. Where
clocks run at a half hour, as in India, the file uses the nearest whole hour and says so. The sun is then
exactly where it should be. Only the clock on the wall is half an hour off, and `middles` gives real times.
"""

import calendar
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

HOURS = 8760

# Our name: column in an EPW row, lowest and highest value that can be true, and what to call it
COLUMNS = {
    "dry_bulb_c": (6, -70, 60, "air temperature"),
    "dew_point_c": (7, -90, 45, "dew point"),
    "relative_humidity": (8, 0, 110, "humidity"),
    "pressure_pa": (9, 31_000, 120_000, "air pressure"),
    "infrared_w_m2": (12, 0, 1000, "heat radiation from the sky"),
    "global_w_m2": (13, 0, 1500, "sunlight on the ground"),
    "direct_w_m2": (14, 0, 1400, "direct sunlight"),
    "diffuse_w_m2": (15, 0, 1000, "diffuse sunlight"),
    "wind_direction_deg": (20, 0, 360, "wind direction"),
    "wind_speed_m_s": (21, 0, 60, "wind speed"),
}


class BadWeather(Exception):
    """The message is safe to show to the user."""


@dataclass
class Weather:
    place: str
    source: str
    latitude: float
    longitude: float
    zone_h: float
    elevation_m: float
    year: int  # of the first row: files made of typical months mix several
    table: dict[str, np.ndarray]

    def __getitem__(self, name: str) -> np.ndarray:
        return self.table[name]

    def middles(self) -> list[datetime]:
        """The middle of each row's hour, in UTC. A year without 29 February, so month and day always fit."""
        year = self.year if not calendar.isleap(self.year) else self.year + 1
        first = datetime(year, 1, 1, tzinfo=UTC) - timedelta(hours=self.zone_h) + timedelta(minutes=30)
        return [first + timedelta(hours=n) for n in range(HOURS)]

    def real_hours(self) -> list[datetime]:
        """When each row's hour began, in UTC. Only for files of one real year; 29 February isn't in them."""
        first = datetime(self.year, 1, 1, tzinfo=UTC)
        days = 366 if calendar.isleap(self.year) else 365
        hours = (first + timedelta(hours=n) for n in range(days * 24))
        return [at - timedelta(hours=self.zone_h) for at in hours if (at.month, at.day) != (2, 29)]

    def summary(self) -> dict[str, Any]:
        air = self["dry_bulb_c"]
        return {
            "hours": len(air),
            "mean_c": round(float(air.mean()), 1),
            "min_c": round(float(air.min()), 1),
            "max_c": round(float(air.max()), 1),
            "sunlight_kwh_m2": round(float(self["global_w_m2"].sum() / 1000), 1),
            "wind_m_s": round(float(self["wind_speed_m_s"].mean()), 1),
        }


def whole_hours(offset_h: float) -> int:
    return math.ceil(offset_h - 0.5)


def _number(text: str, what: str) -> float:
    try:
        return float(text)
    except ValueError as error:
        raise BadWeather(f"We can't read the {what} in this weather file.") from error


def read_epw(text: str) -> Weather:
    lines = [line for line in text.splitlines() if line.strip()]
    place = lines[0].split(",") if lines else []
    if len(place) < 10 or place[0].strip().upper() != "LOCATION" or len(lines) < 9:
        raise BadWeather("This isn't a complete EPW weather file.")
    latitude, longitude, zone, elevation = (_number(cell, "location") for cell in place[6:10])
    if not (abs(latitude) <= 90 and abs(longitude) <= 180 and abs(zone) <= 14 and abs(elevation) < 9000):
        raise BadWeather("The location in this weather file isn't possible.")
    periods = lines[7].split(",")
    if periods[0].strip().upper() != "DATA PERIODS" or [c.strip() for c in periods[1:3]] != ["1", "1"]:
        raise BadWeather("This weather file must have one value for each hour of one year.")
    rows = [line.split(",") for line in lines[8:]]
    if any(len(row) < 22 for row in rows):
        raise BadWeather("Some rows of this weather file are incomplete.")
    rows = [row for row in rows if (row[1].strip(), row[2].strip()) != ("2", "29")]
    if len(rows) != HOURS:
        raise BadWeather(f"This weather file has {len(rows):,} hours. A year needs 8,760.")
    clock = datetime(2025, 1, 1)
    for n, row in enumerate(rows):
        at = clock + timedelta(hours=n)
        if [c.strip().lstrip("0") for c in row[1:4]] != [str(at.month), str(at.day), str(at.hour + 1)]:
            raise BadWeather("The hours in this weather file are not in order.")
    table = {}
    for name, (column, low, high, what) in COLUMNS.items():
        values = np.array([_number(row[column], what) for row in rows])
        if wrong := int((~((values >= low) & (values <= high))).sum()):
            raise BadWeather(f"This weather file has no usable value for {what} in {wrong:,} hours.")
        table[name] = values
    named = ", ".join(cell.strip() for cell in (place[1], place[3]) if cell.strip(" -"))
    year = int(_number(rows[0][0], "year"))
    if not 1900 <= year <= 2100:
        raise BadWeather("The year in this weather file isn't possible.")
    return Weather(
        named, place[4].strip(), latitude, longitude, zone, elevation, year, table
    )  # fmt: skip


# What we ask NASA POWER for. Its hourly values are averages from each whole hour of UTC to the next.
POWER = (
    "T2M", "T2MDEW", "RH2M", "PS", "WS10M", "WD10M", "PRECTOTCORR", "CLOUD_AMT",
    "ALLSKY_SFC_SW_DWN", "ALLSKY_SFC_SW_DNI", "ALLSKY_SFC_SW_DIFF", "ALLSKY_SFC_LW_DWN",
)  # fmt: skip


def from_power(answer: dict[str, Any], year: int, zone_h: int) -> str:
    """An EPW file for one calendar year on a clock `zone_h` hours ahead of UTC."""
    first = datetime(year, 1, 1) - timedelta(hours=zone_h)
    days = 366 if calendar.isleap(year) else 365
    try:
        longitude, latitude, elevation = answer["geometry"]["coordinates"]
        found = answer["properties"]["parameter"]
        hours: list[tuple[datetime, dict[str, float]]] = []
        for n in range(days * 24):
            local = datetime(year, 1, 1) + timedelta(hours=n)
            stamp = f"{first + timedelta(hours=n):%Y%m%d%H}"
            if (local.month, local.day) != (2, 29):
                hours.append((local, {name: float(found[name][stamp]) for name in POWER}))
    except (KeyError, TypeError, ValueError) as error:
        raise BadWeather(f"NASA POWER has hours missing in {year}. Choose another year.") from error
    if any(value <= -999 for _, row in hours for value in row.values()):
        raise BadWeather(f"NASA POWER has hours missing in {year}. Choose another year.")
    weekday = datetime(year, 1, 1).strftime("%A")
    head = [
        f"LOCATION,NASA POWER grid cell,-,-,NASA POWER,-,{latitude},{longitude},{float(zone_h)},{elevation}",
        "DESIGN CONDITIONS,0",
        "TYPICAL/EXTREME PERIODS,0",
        "GROUND TEMPERATURES,0",
        "HOLIDAYS/DAYLIGHT SAVINGS,No,0,0,0",
        f"COMMENTS 1,NASA POWER hourly data for {year}; MERRA-2 and CERES SYN1deg; 29 February left out",
        f"COMMENTS 2,Each row is the average over an hour of the clock UTC{zone_h:+d}",
        f"DATA PERIODS,1,1,Data,{weekday},1/1,12/31",
    ]
    return "\n".join([*head, *_rows(hours)]) + "\n"


def _rows(hours: Iterable[tuple[datetime, dict[str, float]]]) -> Iterable[str]:
    for at, v in hours:
        cloud = round(min(max(v["CLOUD_AMT"], 0), 100) / 10)
        # Columns we have no value for hold the number EPW uses for "missing".
        yield ",".join(
            str(cell)
            for cell in (
                at.year, at.month, at.day, at.hour + 1, 0, "NASA",
                v["T2M"], v["T2MDEW"], min(v["RH2M"], 100), round(v["PS"] * 1000, 1),
                9999, 9999, v["ALLSKY_SFC_LW_DWN"], v["ALLSKY_SFC_SW_DWN"],
                v["ALLSKY_SFC_SW_DNI"], v["ALLSKY_SFC_SW_DIFF"], 999999, 999999, 999999, 9999,
                v["WD10M"], v["WS10M"], cloud, cloud, 9999, 99999, 9, 999999999, 999, 0.999,
                999, 99, 999, v["PRECTOTCORR"], 1,
            )
        )  # fmt: skip
