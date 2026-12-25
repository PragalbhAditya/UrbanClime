"""What a station may send, how to tell that it is well, and how well a model agrees with it.

A station's own value is stored as it came and never changed. The correction in force when it arrived is
stored beside it, so calibrating a station later doesn't rewrite the past.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any, NamedTuple

import numpy as np


class Variable(NamedTuple):
    title: str
    unit: str
    lowest: float  # beyond these a value can't be true, so the sensor or its wiring is broken
    highest: float
    most_correction: float
    steady: float | None = None  # what it can honestly read for hours: still air, night, fog


VARIABLES = {
    "air_temperature": Variable("air temperature", "°C", -40, 60, 10),
    "relative_humidity": Variable("relative humidity", "%", 0, 100, 20, steady=99),
    "surface_temperature": Variable("surface temperature", "°C", -40, 100, 10),
    "wind_speed": Variable("wind speed", "m/s", 0, 60, 5, steady=0),
    "solar_irradiance": Variable("sunlight", "W/m²", 0, 1500, 100, steady=0),
}
OUT_OF_RANGE = "out_of_range"

AHEAD = timedelta(minutes=5)  # how wrong a station's clock may be
OLDEST = timedelta(days=90)  # how long it may keep readings while it can't send them
STUCK = timedelta(hours=5)
STUCK_READINGS = 12
LOW_BATTERY_V = 3.5  # of one lithium cell, near empty
WEAK_SIGNAL_DBM = -85

# In seconds. The finest one that draws a range with at most MOST_POINTS points is used.
BUCKETS = (60, 300, 600, 1800, 3600, 10800, 21600, 86400)
MOST_POINTS = 400
LONGEST = timedelta(days=3 * 366)


def clock_problem(at: datetime, now: datetime) -> str | None:
    if at > now + AHEAD:
        return "This time is in the future. Check the station's clock."
    if at < now - OLDEST:
        return f"This time is more than {OLDEST.days} days old. Check the station's clock."
    return None


def value_problem(variable: str, value: float) -> str | None:
    known = VARIABLES[variable]
    return None if known.lowest <= value <= known.highest else OUT_OF_RANGE


def may_stay(variable: str, value: float) -> bool:
    steady = VARIABLES[variable].steady
    return steady is not None and (value >= steady if steady else value == 0)


def silent_after(interval_s: int) -> timedelta:
    return timedelta(seconds=3 * interval_s + 60)


def state(last_seen: datetime | None, retired: datetime | None, interval_s: int, now: datetime) -> str:
    if retired:
        return "retired"
    if last_seen is None:
        return "waiting"
    return "online" if now - last_seen <= silent_after(interval_s) else "silent"


def problems(status: Mapping[str, Any], impossible: int, stuck: list[str]) -> list[str]:
    found = []
    if (volts := status.get("battery_v")) is not None and volts < LOW_BATTERY_V:
        found.append(f"The battery is low ({volts:.2f} V).")
    if (signal := status.get("signal_dbm")) is not None and signal < WEAK_SIGNAL_DBM:
        found.append(f"The Wi-Fi signal is weak ({signal} dBm).")
    if errors := status.get("sensor_errors"):
        found.append(f"The sensor couldn't be read {errors} {'time' if errors == 1 else 'times'}.")
    if impossible:
        found.append(
            f"{impossible} impossible {'reading' if impossible == 1 else 'readings'} in the last day "
            f"{'is' if impossible == 1 else 'are'} left out of charts and averages."
        )
    found += [
        f"The {VARIABLES[name].title} hasn't changed for hours, so the sensor may be stuck." for name in stuck
    ]
    return found


def bucket(length: timedelta, interval_s: int) -> int:
    """How many seconds each point of a chart covers. Never less than the time between two readings."""
    return next(
        (b for b in BUCKETS if b >= interval_s and length.total_seconds() / b <= MOST_POINTS), BUCKETS[-1]
    )


def agreement(measured: np.ndarray, modelled: np.ndarray) -> dict[str, float | int | None]:
    """Model minus measurement, so a positive bias means that the model is too high."""
    error = modelled - measured
    varies = len(error) > 1 and measured.std() > 0 and modelled.std() > 0
    return {
        "hours": len(error),
        "bias": round(float(error.mean()), 2),
        "mean_absolute_error": round(float(abs(error).mean()), 2),
        "rmse": round(float(np.sqrt((error**2).mean())), 2),
        "r2": round(float(np.corrcoef(measured, modelled)[0, 1] ** 2), 3) if varies else None,
    }
