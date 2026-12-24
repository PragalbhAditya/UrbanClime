"""How much sun and sky reach the outside of a building, from the exact shadows in shade.py.

EnergyPlus can work out shadows itself, but gives up when many things lie behind one another: a row of ten
trees is enough to halve a window's sun by mistake. So it is given two things for every outside surface
instead: the share that is sunlit in every quarter of an hour of the year, and the share of the sky it sees.

It takes them as two thin sheets in front of the surface. One dims the sun, more or less by the hour. The
other hides part of the surface from the sky. EnergyPlus can also read sunlit shares from a file, as
"imported" shading. But then version 26.2.0 forgets the sunlight that window glass and blinds take up.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from app.weather import Weather
from worker.engines.shade import Crown, Prism, arriving
from worker.engines.solar import direction, sun_positions

STEPS = 4  # an hour
EVERY = 7  # days. Shadows move little in a week, and the days between are interpolated.
OPEN = np.array([-np.inf, np.inf, -np.inf, np.inf])


@dataclass
class Face:
    """An outside surface, as points on it."""

    # Its shape in the model, just in front of it, seen from outside
    sheets: list[list[tuple[float, float, float]]]
    points: np.ndarray  # (n, 3)
    normal: np.ndarray
    # Glass lies behind the front of its wall, so light must also pass through the hole.
    along: np.ndarray = field(default_factory=lambda: np.zeros(3))
    depth: float = 0
    room: np.ndarray = field(
        default_factory=lambda: OPEN
    )  # from each point to the hole's left, right, bottom, top


class Light:
    def __init__(self, faces: list[Face], prisms: list[Prism], crowns: list[Crown]) -> None:
        self.faces, self.prisms, self.crowns = faces, prisms, crowns
        counts = [len(f.points) for f in faces]
        self.starts, self.counts = np.cumsum([0, *counts[:-1]]), np.array(counts)
        self.points = np.concatenate([f.points for f in faces])
        self.facing = np.array([f.normal for f in faces])
        self.normals = np.repeat(self.facing, counts, axis=0)
        self.along = np.repeat([f.along for f in faces], counts, axis=0)
        self.depth = np.repeat([f.depth for f in faces], counts)
        self.room = np.concatenate([np.broadcast_to(f.room, (len(f.points), 4)) for f in faces])

    def share(self, towards) -> np.ndarray:
        """The share of the light from one direction that reaches each face. 1 where it comes from behind."""
        square = self.normals @ towards
        index = np.flatnonzero(square > 1e-6)
        travel = self.depth[index] / square[index]
        side, up = travel * (self.along[index] @ towards), travel * towards[2]
        left, right, bottom, top = self.room[index].T
        out = (side >= left) & (side <= right) & (up >= bottom) & (up <= top)
        lit = np.ones(len(self.points))
        lit[index] = 0
        index, travel = index[out], travel[out]
        front = self.points[index] + np.outer(travel, towards)
        lit[index] = arriving(front, towards, self.prisms, self.crowns)
        return np.add.reduceat(lit, self.starts) / self.counts

    def sky(self) -> np.ndarray:
        """The share of an evenly bright sky that reaches each face, out of what it would see in the open."""
        seen = whole = np.zeros(len(self.faces))
        for altitude in np.arange(3.75, 90, 7.5).tolist():
            for azimuth in range(5, 360, 10):
                towards = direction(azimuth, altitude)
                weight = np.maximum(self.facing @ towards, 0) * math.cos(math.radians(altitude))
                seen, whole = seen + weight * self.share(towards), whole + weight
        return np.where(whole > 0, seen / np.maximum(whole, 1e-9), 1)

    def year(self, weather: Weather, progress: Callable[[float], None]) -> np.ndarray:
        """The sunlit share of each face at the end of every step of the year, on the weather file's clock."""
        day = 24 * STEPS
        start = pd.Timestamp(weather.middles()[0]) - pd.Timedelta(minutes=30)
        ends = pd.DatetimeIndex(start + pd.to_timedelta((np.arange(365 * day) + 1) * 60 // STEPS, unit="min"))
        sun = sun_positions(ends, weather.latitude, weather.longitude)
        towards = np.array([direction(a, h) for h, a in sun[["altitude", "azimuth"]].to_numpy()])
        days = range(0, 365, EVERY)
        found = np.ones((len(days), day, len(self.faces)), np.float32)
        for n, date in enumerate(days):
            for step in range(day):
                if towards[date * day + step, 2] > 0:
                    found[n, step] = self.share(towards[date * day + step])
            progress((n + 1) / len(days))
        before, part = np.divmod(np.arange(365), EVERY)
        after = np.minimum(before + 1, len(days) - 1)
        share = (part / EVERY).astype(np.float32)[:, None, None]
        return (found[before] * (1 - share) + found[after] * share).reshape(365 * day, -1)


def save(lit: np.ndarray, file: Path) -> None:
    """As EnergyPlus reads it: a row for every step of the year and a column for every sheet.

    EnergyPlus passes over a sheet for a whole hour if it is clear at the end of that hour. And it takes the
    sky to be seen through a sheet at its lowest, unless it is clear at the end of the day. These sheets are
    for the sun alone, so they are clear then. They are shut for a moment just after midnight, because
    EnergyPlus would otherwise work out the sky again for every step.
    """
    cells = np.rint(lit * 1000).astype(np.int16).reshape(8760, STEPS, lit.shape[1])
    cells[:, -1][(cells[:, -1] == 1000) & (cells.min(1) < 1000)] = 999
    cells[::24, 0], cells[23::24] = 0, 1000
    text = np.array([f"{n / 1000:g}" for n in range(1001)])
    with file.open("w") as out:
        out.write(",".join(["Step", *(f"Sun {n}" for n in range(lit.shape[1]))]) + "\n")
        for step, row in enumerate(cells.reshape(8760 * STEPS, lit.shape[1])):
            out.write(",".join([str(step + 1), *text[row]]) + "\n")
