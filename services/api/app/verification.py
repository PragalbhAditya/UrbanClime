"""Did an intervention change a place, or was it only the weather?

Difference in differences: how the places with the intervention changed from before to after, less how the
places without it changed over the same days. Days take after one another, so many days hold less than they
seem to: the uncertainty counts only as many days as are worth one another's independent day.
See docs/scientific-methodology/interventions.md.
"""

import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

import numpy as np

from app.statistics import quantile

METHOD = (
    "Difference in differences of daily values. A day counts when every station has at least 22 of the same "
    "24 hours. The 95% interval is Welch's, with the number of days reduced by how much each day takes after "
    "the one before (lag-1 autocorrelation, corrected for short series)."
)
FEWEST_DAYS = 14  # on each side
WHOLE_DAY = 22  # hours
# How far the difference between two places moves when nothing was built, in 19 of 20 comparisons of 30 to 90
# days: eight pairs of airports, January 2024 to August 2025. Seasons do this, and an interval worked out from
# the days alone doesn't show it.
DRIFT = {"air_temperature": {"mean": 0.7, "hottest": 0.9, "coolest": 0.9}}
MOST_CARRIED = 0.95
MEASURES: dict[str, Callable[[np.ndarray], Any]] = {"mean": np.mean, "hottest": np.max, "coolest": np.min}


class Shift(NamedTuple):
    change: float
    error: float
    low: float
    high: float

    @property
    def clear(self) -> bool:
        return self.low > 0 or self.high < 0


def _mean(days: np.ndarray) -> tuple[float, float, float]:
    """The average, the square of its standard error, and how many independent days that rests on."""
    known = np.isfinite(days)
    n = int(known.sum())
    rest = np.where(known, days - days[known].mean(), 0)
    variance = (rest**2).sum() / (n - 1)
    pairs = known[1:] & known[:-1]
    # In a series without gaps this is the usual estimate. With gaps, only neighbouring days are compared.
    carried = 0.0
    if variance > 0:
        carried = (rest[1:] * rest[:-1]).sum() / max(pairs.sum(), 1) * (n - 1) / (rest**2).sum()
    if n > 4:
        carried = (carried + 1 / n) / (1 - 3 / n)  # short series hide some of it
    carried = min(max(carried, 0.0), MOST_CARRIED)
    worth = max(n * (1 - carried) / (1 + carried), 2.0)
    return float(days[known].mean()), float(variance / worth), worth


def shift(before: np.ndarray, after: np.ndarray) -> Shift | None:
    """Change of the average between two runs of days, NaN where a day is missing."""
    if min(np.isfinite(before).sum(), np.isfinite(after).sum()) < 3:
        return None
    (old, a, n), (new, b, m) = _mean(before), _mean(after)
    if a + b < 1e-12:
        return None
    freedom = (a + b) ** 2 / (a**2 / (n - 1) + b**2 / (m - 1))
    error = math.sqrt(a + b)
    reach = quantile(freedom) * error
    return Shift(new - old, error, new - old - reach, new - old + reach)


def by_day(
    stations: Sequence[Mapping[datetime, float]], zone: str, first: date, days: int
) -> dict[str, np.ndarray]:
    """For each measure, a row for each station and a column for each day where they are. Only hours that
    every station measured count, or one that sleeps at night would look hot."""
    shared = set(stations[0]).intersection(*stations[1:])
    clock = ZoneInfo(zone)
    hours: dict[int, list[datetime]] = defaultdict(list)
    for at in shared:
        hours[(at.astimezone(clock).date() - first).days].append(at)
    found = {name: np.full((len(stations), days), np.nan) for name in MEASURES}
    for day, of_day in hours.items():
        if 0 <= day < days and len(of_day) >= WHOLE_DAY:
            values = np.array([[station[at] for at in of_day] for station in stations])
            for name, measure in MEASURES.items():
                found[name][:, day] = measure(values, axis=1)  # type: ignore[call-arg]
    return found


def whole_days(hours: Iterable[datetime], zone: str, first: date, days: int) -> int:
    """On how many days one station measured enough, whatever the others did."""
    clock = ZoneInfo(zone)
    count: dict[int, int] = defaultdict(int)
    for at in hours:
        count[(at.astimezone(clock).date() - first).days] += 1
    return sum(1 for day, n in count.items() if 0 <= day < days and n >= WHOLE_DAY)


def _simulated_days(file: Mapping[str, Any], room_id: str, measure: str) -> dict[tuple[int, int], float]:
    values = next(r["values"] for r in file["rooms"] if r["id"] == room_id)
    start = datetime.fromisoformat(file["start"]).replace(tzinfo=None)
    days: dict[tuple[int, int], list[float]] = defaultdict(list)
    for n, value in enumerate(values):
        at = start + timedelta(hours=n)
        days[at.month, at.day].append(float(value))
    return {day: float(MEASURES[measure](np.array(hours))) for day, hours in days.items()}


def predicted(
    before: Mapping[str, Any], after: Mapping[str, Any], room_id: str, days: Iterable[date], measure: str
) -> float | None:
    """The difference between two simulated years on the same days of the year as were measured."""
    old, new = (_simulated_days(file, room_id, measure) for file in (before, after))
    wanted = [(d.month, d.day) for d in days if (d.month, d.day) in old and (d.month, d.day) in new]
    return float(np.mean([new[d] - old[d] for d in wanted])) if wanted else None


def metres_apart(a: Sequence[float], b: Sequence[float]) -> float:
    """Between two longitudes and latitudes. Good to under 1% over the distances of a study."""
    across = math.radians(b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    return 6_371_000 * math.hypot(across, math.radians(b[1] - a[1]))
