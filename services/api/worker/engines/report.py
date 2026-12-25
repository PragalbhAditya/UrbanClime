"""Writes a report: a PDF for people, and its numbers as files for a spreadsheet.

It gets everything in input.json and the maps beside it, and adds nothing of its own except the words in
report_words.py. The same input gives exactly the same files.
"""

import hashlib
import io
import json
import math
import re
import tempfile
import unicodedata
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import cached_property
from importlib.metadata import version
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import typst
from shapely.geometry import Polygon

from app.comparison import SAME, SETTINGS
from app.scene import Building, Room, Scene, Storey, edges, facing_deg, stretches
from worker.engines import drawing, report_words, tables
from worker.engines.shade import ceiling_height, floors, interiors
from worker.engines.solar import sun_positions

NAME = "UrbanClime report"
LAYOUT = "1.0"
VERSION = f"{LAYOUT} (Typst {version('typst')})"
FILES = Path(__file__).parent / "report_files"
MOST_ROWS = 120  # of one table on paper. The rest is in the data files, and the report says so
MOST_PLANS = 24
MOST_ROOM_MAPS = 12
COMPASS = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
Block = dict[str, Any]


def validate(folder: Path) -> list[str]:
    return [] if json.loads((folder / "input.json").read_text())["designs"] else ["There is no design."]


def run(folder: Path, out: Path, progress: Callable[[float], None]) -> dict:
    given = Given.load(folder)
    chapters = [summary(given)]
    for part, write in (
        ("site", site),
        ("architecture", architecture),
        ("climate", climate),
        ("comparison", compare),
    ):
        if part in given.parts:
            chapters.append(write(given))
        progress(0.1 + 0.15 * len(chapters))
    chapters.append(appendix(given))
    pages = typeset(given, chapters, out / "report.pdf")
    progress(0.9)
    bundle(given, out / "data.zip")
    return {
        "engine": NAME,
        "engine_version": VERSION,
        "validation": "unvalidated",
        "outputs": ["report.pdf", "data.zip"],
        "assumptions": [],
        "warnings": missing(given),
        "summary": {"pages": pages, "findings": findings(given)},
    }


# What it was given


@dataclass
class Design:
    name: str
    data: dict[str, Any]
    scene: Scene
    thickness: dict[str, float] = field(repr=False)

    @cached_property
    def rooms(self) -> list[tuple[Building, Storey, Room]]:
        return [(b, s, r) for b in self.scene.buildings for s in b.storeys for r in s.rooms]

    @cached_property
    def numbers(self) -> dict[str, int]:
        """Each room's number on the plans and in the tables."""
        return {room.id: n for n, (_, _, room) in enumerate(self.rooms, 1)}

    def place(self, building: Building, storey: Storey) -> str:
        """The name of a storey, with its building when there are several."""
        return storey.name if len(self.scene.buildings) < 2 else f"{building.name}, {storey.name}"

    @cached_property
    def openings(self) -> list["Window"]:
        return openings(self)

    @cached_property
    def facts(self) -> list[dict[str, Any]]:
        return room_facts(self)


@dataclass
class Given:
    folder: Path
    data: dict[str, Any]
    sha256: str
    designs: list[Design]
    thickness: dict[str, float] = field(repr=False)

    @classmethod
    def load(cls, folder: Path) -> "Given":
        content = (folder / "input.json").read_bytes()
        data = json.loads(content)
        thickness = {
            k: sum(layer["thickness_m"] for layer in c["layers"]) for k, c in data["constructions"].items()
        }
        designs = [Design(d["name"], d, Scene.model_validate(d["scene"]), thickness) for d in data["designs"]]
        return cls(folder, data, hashlib.sha256(content).hexdigest(), designs, thickness)

    def __getitem__(self, name: str) -> Any:
        return self.data[name]

    @property
    def parts(self) -> list[str]:
        return self["report"]["parts"]

    @cached_property
    def colours(self) -> dict[str, str]:
        return {id: m["color"] for id, m in self["materials"].items()}

    @cached_property
    def runs(self) -> dict[tuple[str, int], dict[str, Any]]:
        return {(run["study"], run["design"]): run for run in self["runs"]}

    def of(self, study: str) -> list[tuple[Design, dict[str, Any]]]:
        return [(d, self.runs[study, n]) for n, d in enumerate(self.designs) if (study, n) in self.runs]

    def map(self, run: dict[str, Any], name: str) -> dict[str, Any] | None:
        return json.loads((self.folder / run["maps"][name]).read_text()) if name in run["maps"] else None

    @cached_property
    def plot(self) -> Polygon | None:
        found = self["site"] and self["site"]["plot"]
        return Polygon(found["coordinates"][0], found["coordinates"][1:]) if found else None

    @cached_property
    def measures(self) -> list[dict[str, Any]]:
        """Those with a value for some design."""
        rows = self["comparison"]["measures"]
        return [m for m in rows if any(v is not None for v in m["values"])]

    def measure(self, key: str) -> list[float | None]:
        return next((m["values"] for m in self.measures if m["key"] == key), [None] * len(self.designs))

    def when(self, moment: str) -> str:
        return day(datetime.fromisoformat(moment).astimezone(ZoneInfo(self["time_zone"])).date())


# Numbers and dates in words


def day(of: date) -> str:
    return f"{of.day} {of:%B} {of.year}"


def number(value: float | None, digits: int | None = None) -> str:
    """With commas, a real minus sign, and only the digits that matter."""
    if value is None:
        return "–"
    if digits is None:
        digits = 0 if abs(value) >= 100 or value == round(value) else 1 if abs(value) >= 1 else 2
    return f"{value:,.{digits}f}".replace("-", "−")


def amount(value: float | None, unit: str) -> str:
    if value is None:
        return "–"
    joined = {"%": f"{number(value)}%", "": number(value)}
    return joined.get(unit, f"{number(value)} {unit}")


def many(count: int, one: str, more: str = "") -> str:
    return f"{count:,} {one if count == 1 else more or one + 's'}"


def listed(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def facing(degrees: float) -> str:
    return COMPASS[round(degrees / 45) % 8]


def capital(text: str) -> str:
    return text[:1].upper() + text[1:]


# Pieces of a page


def chapter(title: str, about: str, blocks: Iterable[Block | None]) -> dict[str, Any]:
    return {"title": title, "about": about, "blocks": [b for b in blocks if b]}


def heading(text: str, level: int = 2) -> Block:
    return {"type": "heading", "text": text, "level": level}


def paragraph(text: str, soft: bool = False, sticky: bool = False) -> Block:
    """A sticky one is never the last thing on a page."""
    return {"type": "paragraph", "text": text, "soft": soft, "sticky": sticky}


def bullets(items: Sequence[str]) -> Block | None:
    return {"type": "bullets", "items": list(items)} if items else None


def note(text: str) -> Block:
    return {"type": "note", "text": text}


def facts(rows: Iterable[tuple[str, str | None]]) -> Block:
    return {"type": "facts", "rows": [[label, value] for label, value in rows if value]}


def table(
    columns: Sequence[str], rows: Sequence[Sequence[str]], more: str = "the data files", bold: bool = False
) -> Block | None:
    """A column like ">0.8 Area" lines up on the right, has a share of 0.8 of the width, and is called Area.
    With `bold`, what stands between two pairs of stars is set in bold. Only where no name can stand: names
    may contain stars."""
    if not rows:
        return None
    left_out = len(rows) - MOST_ROWS
    shares = [column.partition(" ") for column in columns]
    return {
        "type": "table",
        "columns": [
            {
                "title": title,
                "align": "right" if share[0] == ">" else "left",
                "width": float(share.lstrip(">")),
            }
            for share, _, title in shares
        ],
        "rows": [[str(cell) for cell in row] for row in rows[:MOST_ROWS]],
        "bold": bold,
        "note": f"{many(left_out, 'more row')} in {more}." if left_out > 0 else "",
    }


def figure(drawn: drawing.Figure, caption: str, alt: str) -> Block:
    return {"type": "figure", **drawn.drawn(), "caption": caption, "alt": alt}


def side_by_side(figures: Sequence[Block], columns: int = 2) -> Block | None:
    return {"type": "figures", "figures": list(figures), "columns": columns} if figures else None


HALF = (drawing.WIDE - 16) / 2


# Summary


def missing(given: Given) -> list[str]:
    """What the report can't say, and why, so that nobody takes silence for an answer."""
    said = []
    if given["site"] is None:
        said.append(
            "The project has no plot yet, so there is no site plan and no share of the plot built on."
        )
    states = {
        "none": "{study} was not calculated for {name}.",
        "running": "{study} for {name} had not finished when this report was made.",
        "older_version": "{study} was calculated for an older version of {name}, so it is left out.",
        "other_conditions": "{study} for {name} was calculated under other conditions than the rest, so it "
        "is shown but not compared.",
    }
    for study in given["comparison"]["studies"]:
        rows = defaultdict(list)
        for one, run in zip(given.designs, study["runs"], strict=True):
            rows[run["state"]].append(one.name)
        title = report_words.STUDIES[study["study"]]["title"]
        if study.get("again") and {"used", "other_conditions"} & rows.keys():
            said.append(
                f"{title} was calculated before the plot or its surroundings last changed, so it doesn't "
                "include that change."
            )
        for state, names in rows.items():
            if state in states:
                said.append(states[state].format(study=title, name=listed(names)))
    return said


def _less(value: float, than: float) -> str:
    return f"{number(100 * (than - value) / than, 0)}% less"


def findings(given: Given) -> list[str]:
    """What the numbers say, in sentences. Differences under 1% are called no real difference."""
    names, said = [d.name for d in given.designs], []

    def best(key: str, more: str, one: str, none: str) -> None:
        measure = next((m for m in given.measures if m["key"] == key), None)
        if measure is None:
            return
        there = [(v, n) for v, n in zip(measure["values"], names, strict=True) if v is not None]
        if len(there) == 1:
            said.append(one.format(name=there[0][1], value=amount(there[0][0], measure["unit"])))
            return
        there.sort(key=lambda pair: pair[0], reverse=measure["better"] == "more")
        (top, name), (last, other) = there[0], there[-1]
        if abs(top - last) <= SAME * max(abs(top), abs(last)):
            said.append(none)
            return
        value, against = amount(top, measure["unit"]), amount(last, measure["unit"])
        said.append(more.format(name=name, value=value, other=other, against=against))

    best(
        "electricity_kwh_m2",
        "{name} needs the least electricity for its size: {value}, against {against} for {other}.",
        "For its size, {name} needs this much electricity: {value}.",
        "The designs need practically the same electricity for each m² of floor.",
    )
    said += _cooling(given)
    best(
        "hot_hours",
        "Rooms are too hot for the shortest time in {name}: {value}, against {against} in {other}.",
        "Rooms people use are too hot for {value} in {name}.",
        "Rooms are too hot for practically the same time in every design.",
    )
    best(
        "enough_daylight",
        "{name} has enough daylight on the most floor: {value}, against {against} in {other}.",
        "{value} of the floor studied in {name} has enough daylight.",
        "Enough daylight reaches practically the same share of the floor in every design.",
    )
    best(
        "strong_heat_h",
        "Outdoors, strong heat stress is shortest in {name}: {value}, against {against} in {other}.",
        "Outdoors, strong heat stress lasts {value} on average over the ground of {name}.",
        "Strong heat stress outdoors lasts practically as long in every design.",
    )
    best(
        "build_cost",
        "{name} costs the least to build: {value}, against {against} for {other}, by the prices "
        "entered in the project.",
        "{name} costs {value} to build, by the prices entered in the project.",
        "The designs cost practically the same to build, by the prices entered in the project.",
    )
    return said


def _cooling(given: Given) -> list[str]:
    """How much cooling each design saves against the first."""
    heat, power = given.measure("cooling_kwh"), given.measure("electricity_kwh")
    said = []
    for n, one in enumerate(given.designs[1:], 1):
        before, after = heat[0], heat[n]
        if not before or after is None or abs(before - after) <= SAME * max(before, after):
            continue
        way = "less" if after < before else "more"
        share = f" ({number(100 * abs(before - after) / before, 0)}%)"
        text = f"Compared with {given.designs[0].name}, cooling takes "
        text += f"{amount(abs(before - after), 'kWh')}{share} "
        text += f"{way} heat out of {one.name} in a year"
        used, now = power[0], power[n]
        if used is not None and now is not None and abs(used - now) > SAME * max(used, now):
            text += (
                f", and {'saves' if now < used else 'costs'} {amount(abs(used - now), 'kWh')} of electricity "
                "in all, lights and equipment included"
                if (now < used) == (after < before)
                else f", but in all it needs {amount(abs(used - now), 'kWh')} "
                f"{'less' if now < used else 'more'} electricity"
            )
        said.append(text + ".")
    return said


def verdict(given: Given) -> str:
    """Which design is best on every goal, if there is one."""
    comparison = given["comparison"]
    if len(given.designs) < 2:
        return ""
    labels = {m["key"]: m["label"][0].lower() + m["label"][1:] for m in comparison["measures"]}
    goals = [labels[k] for k in comparison["goals"]]
    beaten = [d["beaten_by"] for d in comparison["designs"]]
    if not goals or all(b is None for b in beaten):
        return "These designs can't be ranked yet, because no study was calculated for all of them alike."
    standing = [d.name for d, b in zip(given.designs, beaten, strict=True) if b == []]
    aims = f"Looking at {listed(goals)}, "
    if len(standing) == 1:
        return f"{aims}{standing[0]} is at least as good as every other design on each, and better on some."
    if len(standing) == len(given.designs):
        text = "no design is best on everything. Each is better on something, so the choice depends on "
        return f"{aims}{text}what matters most."
    return (
        f"{aims}{listed(standing)} each do better on something. For each of the others, one of these is at "
        "least as good on every goal and better on some."
    )


def summary(given: Given) -> dict[str, Any]:
    report = given["report"]
    found = findings(given)
    studied = [s for s in report_words.STUDIES if given.of(s)]
    return chapter(
        "Summary",
        "",
        [
            *(paragraph(p) for p in report["introduction"].split("\n") if p.strip()),
            heading("What was found") if found else None,
            paragraph(verdict(given)) if verdict(given) else None,
            bullets(found),
            note(
                "No study was finished for these designs, so this report says nothing about how they perform."
            )
            if not studied
            else note(
                "These figures are simulated. None of them has been confirmed by measurements at this site."
            ),
            *(
                [
                    heading("How far each result has been checked"),
                    table(
                        ["1 Result", "1.1 Calculated with", "2.4 Checked"],
                        [
                            [
                                report_words.STUDIES[s]["title"],
                                given.of(s)[0][1]["engine_name"],
                                report_words.VALIDATION[given.of(s)[0][1]["validation"]],
                            ]
                            for s in studied
                        ],
                    ),
                    paragraph(
                        "The appendix says what was checked, how large the errors were, and what is "
                        "left out.",
                        True,
                    ),
                ]
                if studied
                else []
            ),
            heading("Key figures"),
            _measures(given),
            *([heading("Not in this report"), bullets(missing(given))] if missing(given) else []),
        ],
    )


def _measures(given: Given) -> Block | None:
    """Every measure with a value, one column for each design."""
    rows = []
    for m in given.measures:
        values = [v for v in m["values"] if v is not None]
        best = (min if m["better"] == "less" else max)(values) if m["better"] and len(values) > 1 else None
        apart = best is not None and max(values) - min(values) > SAME * max(map(abs, values))
        cells = [
            f"**{number(v)}**" if apart and v == best else number(v) for v in m["values"]
        ]  # the template sets what is between stars in bold
        rows.append([m["label"], m["unit"], *cells])
    count = len(given.designs)
    found = table(["2.3 ", "1.1 Unit", *(f">1 {d.name}" for d in given.designs)], rows, bold=True)
    if found:
        if count > 1:
            found["note"] = "The best of each row is in bold where more or less of it is always better. "
            found["note"] += "A dash means there is no result to compare."
    return found


# The site


def site(given: Given) -> dict[str, Any]:
    about = "Where the project is, and what surrounds it."
    found = given["site"]
    if found is None:
        return chapter("Site", about, [note("The project has no plot yet.")])
    size = found["measurements"]
    longitude, latitude = size["center"]
    ring = list(given.plot.exterior.coords) if given.plot else []
    sides = [math.dist(a, b) for a, b in zip(ring, ring[1:], strict=False)]
    plan = drawing.site_plan(found, given.designs[0].scene, given.colours, given.thickness)
    return chapter(
        "Site",
        about,
        [
            facts(
                [
                    ("Project", given["project"]["name"]),
                    ("Kind", report_words.PROJECT[given["project"]["type"]]),
                    ("About", given["project"]["description"] or None),
                    (
                        "Middle of the plot",
                        f"{_degrees(latitude, 'N', 'S')}, {_degrees(longitude, 'E', 'W')}",
                    ),
                    ("Area", f"{number(size['area_m2'], 0)} m²"),
                    ("Perimeter", f"{number(size['perimeter_m'], 1)} m"),
                    (
                        "Sides",
                        ", ".join(number(s, 1) for s in sides) + " m" if 0 < len(sides) <= 12 else None,
                    ),
                    ("Outline", f"{report_words.PLOT[found['origin']]}. Not a land survey"),
                    ("Local time", given["time_zone"]),
                ]
            ),
            figure(
                plan,
                f"The site with {given.designs[0].name}. North is up. {_guessed(found)}{_credit(found)}",
                "Plan of the plot, its surroundings and the design",
            ),
            heading("Surroundings"),
            *_surroundings(given),
            heading("Weather and sun"),
            *_weather(given),
            *_sun(given),
        ],
    )


def _degrees(value: float, plus: str, minus: str) -> str:
    return f"{abs(value):.5f}° {plus if value >= 0 else minus}"


def _credit(found: dict[str, Any]) -> str:
    kinds = {f["source"] for f in found["features"] if f["origin"] == "openstreetmap"}
    return "Surroundings: © OpenStreetMap contributors." if kinds else ""


WAY_WORDS = {"road": "roads at", "footpath": "footpaths at"}


def _surroundings(given: Given) -> list[Block | None]:
    features = given["site"]["features"]
    if not features:
        return [
            paragraph(
                "No surroundings have been added to the project, so neighbours, roads and trees outside "
                "the plot are not known here and cast no shadow in the simulations."
            )
        ]
    kinds = defaultdict(list)
    for row in features:
        kinds[row["kind"]].append(row)
    rows = []
    for kind, title in report_words.SURROUNDINGS.items():
        if mine := kinds.get(kind):
            sources = sorted({f["source"] for f in mine})
            rows.append([title, number(len(mine)), _detail(kind, mine), "; ".join(sources[:3])])
    roads = sorted({(f["name"], f["width_m"]) for f in kinds["road"] if f["name"]}, key=lambda r: r[0])
    return [
        table(["1 ", ">0.6 Number", "2.2 Known about them", "1.6 Source"], rows),
        table(
            ["3 Road", ">1 Width"],
            [[name, f"{number(width, 1)} m" if width else "not recorded"] for name, width in roads[:20]],
        ),
    ]


def _detail(kind: str, rows: list[dict[str, Any]]) -> str:
    if kind == "building":
        heights = [f["height_m"] for f in rows if f["height_m"]]
        if not heights:
            return "No heights recorded, so none of them casts a shadow in the simulations"
        unknown = len(rows) - len(heights)
        rest = f". {many(unknown, 'has', 'have')} no recorded height" if unknown else ""
        return f"Up to {number(max(heights), 1)} m high{rest}"
    if kind == "elevation":
        heights = [f["elevation_m"] for f in rows if f["elevation_m"] is not None]
        size = rows[0]["resolution_m"]
        rough = f". From a {number(size)} m grid, too coarse for the slope of a small plot" if size else ""
        return (
            f"{number(min(heights), 1)} to {number(max(heights), 1)} m above sea level{rough}"
            if heights
            else ""
        )
    if kind in ("road", "footpath"):
        return f"{sum(1 for f in rows if f['width_m']) or 'None'} with a recorded width"
    return ""


def _guessed(found: dict[str, Any]) -> str:
    kinds = {f["kind"] for f in found["features"] if not f["width_m"]}
    wide = [f"{word} {drawing.WAYS[kind]:g} m" for kind, word in WAY_WORDS.items() if kind in kinds]
    return f"Drawn where no width is recorded: {listed(wide)}. " if wide else ""


def _weather(given: Given) -> list[Block | None]:
    blocks: list[Block | None] = []
    for w in given["weather_years"]:
        s = w["summary"]
        blocks += [
            facts(
                [
                    ("Weather used", w["name"]),
                    (
                        "Outdoor air",
                        f"{number(s['min_c'], 1)} to {number(s['max_c'], 1)} °C, on average "
                        f"{number(s['mean_c'], 1)} °C",
                    ),
                    ("Sunlight in a year", f"{number(s['sunlight_kwh_m2'], 0)} kWh/m² on level ground"),
                    ("Average wind", f"{number(s['wind_m_s'], 1)} m/s"),
                ]
            ),
            paragraph(" ".join(w["notes"]), True) if w["notes"] else None,
        ]
    if not blocks:
        blocks.append(paragraph("No study in this report used weather, so there is none to describe."))
    return blocks


def solar_days(given: Given) -> list[dict[str, Any]]:
    """The sun on the longest and shortest day and when they are equal, in local time."""
    origin, zone = given.designs[0].scene.origin, given["time_zone"]
    year = datetime.fromisoformat(given["report"]["made_at"]).year
    found = []
    for month in (6, 3, 12):
        first = pd.Timestamp(year=year, month=month, day=21, tz=zone)
        moments = pd.date_range(first, first + timedelta(days=1), freq="5min", inclusive="left")
        sun = sun_positions(pd.DatetimeIndex(moments), origin.latitude, origin.longitude)
        up = sun[sun.altitude > 0]
        way = [
            ((at - first) / timedelta(hours=1), float(altitude), float(azimuth))
            for at, altitude, azimuth in zip(up.index, up["altitude"], up["azimuth"], strict=True)
        ]
        found.append(
            {
                "date": first.date(),
                "way": way,
                "hours": month != 3,
                "rises": f"{up.index[0]:%H:%M}" if len(way) not in (0, len(moments)) else "–",
                "sets": f"{up.index[-1]:%H:%M}" if len(way) not in (0, len(moments)) else "–",
                "length_h": len(way) / 12,
                "highest": max((a for _, a, _ in way), default=0.0),
            }
        )
    return found


def _sun(given: Given) -> list[Block | None]:
    days = solar_days(given)
    fig = drawing.sun_path(days, 270)
    return [
        figure(
            fig,
            "The sun's way across the sky on 21 June, 21 March and 21 December, with the hour by the "
            "clock. The "
            "edge is the horizon and the middle is straight above.",
            "Sun path diagram",
        ),
        table(
            ["1.4 Day", ">1 Sun rises", ">1 Sun sets", ">1.4 Time above the horizon", ">1 Highest"],
            [
                [
                    day(d["date"]),
                    d["rises"],
                    d["sets"],
                    f"{number(d['length_h'], 1)} h",
                    f"{number(d['highest'], 0)}°",
                ]
                for d in days
            ],
        ),
        paragraph(
            "Calculated for this place with NREL's Solar Position Algorithm, to the nearest 5 minutes.", True
        ),
    ]


# The designs


def architecture(given: Given) -> dict[str, Any]:
    blocks: list[Block | None] = []
    seen: dict[str, tuple[str, str]] = {}
    plans = 0
    for one, amounts in zip(
        given.designs, (d["amounts"] for d in given["comparison"]["designs"]), strict=True
    ):
        by = f" by {one.data['saved_by']}" if one.data["saved_by"] else ""
        blocks += [
            heading(one.name),
            paragraph(
                f"Version {one.data['revision']}, saved on {given.when(one.data['saved_at'])}{by}.",
                True,
                True,
            ),
        ]
        if not one.scene.buildings:
            blocks.append(note("This design has no buildings yet."))
            continue
        views = [
            figure(
                drawing.view(one.scene, given.colours, given.thickness, turn, HALF, 210),
                f"From the {facing(turn)}",
                f"{one.name} seen from the {facing(turn)}",
            )
            for turn in (135, 315)
        ]
        blocks += [
            side_by_side(views),
            paragraph(
                "Drawn without perspective. The shading only tells sides apart and isn't sunlight.", True
            ),
            _amounts(one, amounts),
        ]
        rows: list[list[str]] = []
        for building in one.scene.buildings:
            for storey, low in floors(building):
                if not storey.rooms:
                    continue
                name = one.place(building, storey)
                look = _look(storey)
                if look in seen:
                    where, other = seen[look]
                    blocks.append(paragraph(f"{capital(name)} has the same plan as {where} in {other}."))
                    continue
                seen[look] = (name, one.name)
                rows += _rooms(one, building, storey)
                if plans == MOST_PLANS:
                    continue
                plans += 1
                plan = drawing.floor_plan(building, storey, one.numbers, given.thickness, drawing.WIDE)
                above = "Floor level with the ground"
                if low:
                    above = f"Floor {number(abs(low), 2)} m {'above' if low > 0 else 'below'} the ground"
                blocks.append(
                    figure(
                        plan,
                        f"{name}. {above}, {number(storey.height_m, 2)} m from floor to floor.",
                        f"Floor plan of {name}",
                    )
                )
        if plans == MOST_PLANS:
            blocks.append(paragraph(f"Only the first {MOST_PLANS} different plans are drawn.", True))
        if rows:
            blocks += [
                heading("Rooms", 3),
                table(
                    [
                        ">0.45 No.",
                        "1.9 Room",
                        "1.5 Storey",
                        ">1.35 Size",
                        ">0.9 Area",
                        ">1 Volume",
                        ">1 Windows",
                        ">0.8 Of floor",
                    ],
                    rows,
                    "rooms.csv",
                ),
                paragraph(
                    "Sizes, areas and volumes are clear ones: between the faces of walls, and from floor to "
                    "ceiling. A room that isn't a rectangle has the size of the rectangle around it.",
                    True,
                ),
            ]
        blocks += _openings(given, one)
    blocks += _constructions(given)
    return chapter("Architecture", "What was designed: its form, rooms, windows and materials.", blocks)


def _look(storey: Storey) -> str:
    """What a floor plan shows, so that the same one isn't drawn twice."""
    rooms = [
        [
            r.name,
            r.use,
            [
                [w.start, [[o.kind, o.offset_m, o.width_m, o.height_m, o.sill_m] for o in w.openings]]
                for w in r.walls
            ],
        ]
        for r in storey.rooms
    ]
    return json.dumps([storey.height_m, rooms])


def _amounts(one: Design, found: dict[str, Any]) -> Block:
    tops = [low + s.height_m for b in one.scene.buildings for s, low in floors(b)]
    storeys = [len(b.storeys) for b in one.scene.buildings]
    turned = {round(b.rotation_deg % 360, 1) for b in one.scene.buildings} - {0.0}
    return facts(
        [
            ("Buildings", many(len(storeys), "building") + f", up to {many(max(storeys), 'storey')}"),
            ("Height", f"{number(max(tops), 1)} m above the ground"),
            ("Floor area", f"{number(found['floor_m2'], 1)} m², measured to the middle of the walls"),
            (
                "Ground built on",
                f"{number(found['footprint_m2'], 1)} m²"
                + (
                    f", {number(found['coverage_percent'], 1)}% of the plot"
                    if found["coverage_percent"] is not None
                    else ""
                ),
            ),
            (
                "Floor area ratio",
                number(found["floor_area_ratio"], 2) if found["floor_area_ratio"] is not None else None,
            ),
            (
                "Green ground",
                f"{number(found['green_m2'], 0)} m²"
                + (
                    f", {number(found['green_percent'], 1)}% of the plot"
                    if found["green_percent"] is not None
                    else ""
                ),
            ),
            ("Trees", number(found["trees"])),
            (
                "Turned",
                f"{listed([number(t, 1) + '°' for t in sorted(turned)])} anticlockwise from true north"
                if turned
                else "Its axes run to true north and east",
            ),
        ]
    )


@dataclass
class Window:
    building: Building
    storey: Storey
    room: Room
    opening: Any
    faces: float  # clockwise from true north
    outside: bool


def openings(one: Design) -> list[Window]:
    found = []
    for building in one.scene.buildings:
        for storey in building.storeys:
            beyond = stretches(storey)
            for room in storey.rooms:
                for wall, a, b in edges(room):
                    for o in wall.openings:
                        middle = o.offset_m + o.width_m / 2
                        part = next((p for p in beyond[wall.id] if p.start_m <= middle <= p.end_m), None)
                        outside = part is not None and part.room_id is None
                        found.append(Window(building, storey, room, o, facing_deg(building, a, b), outside))
    return found


def room_facts(one: Design) -> list[dict[str, Any]]:
    glass: dict[str, float] = defaultdict(float)
    for w in one.openings:
        if w.opening.kind == "window" and w.outside:
            glass[w.room.id] += w.opening.width_m * w.opening.height_m
    found = []
    for building in one.scene.buildings:
        for storey in building.storeys:
            clear = interiors(storey, one.thickness)
            for room in storey.rooms:
                high = ceiling_height(building, storey, room, one.thickness)
                longer, shorter = drawing.clear_size(clear[room.id])
                found.append(
                    {
                        "id": room.id,
                        "number": one.numbers[room.id],
                        "name": room.name,
                        "use": room.use.value,
                        "storey": storey.name,
                        "building": building.name,
                        "longer_m": longer,
                        "shorter_m": shorter,
                        "area_m2": clear[room.id].area,
                        "height_m": high,
                        "volume_m3": clear[room.id].area * high,
                        "window_m2": glass[room.id],
                    }
                )
    return found


def _rooms(one: Design, building: Building, storey: Storey) -> list[list[str]]:
    here = {room.id for room in storey.rooms}
    return [
        [
            str(r["number"]),
            r["name"],
            one.place(building, storey),
            f"{r['longer_m']:.2f} × {r['shorter_m']:.2f} m",
            f"{r['area_m2']:.1f} m²",
            f"{r['volume_m3']:.0f} m³",
            f"{r['window_m2']:.1f} m²" if r["window_m2"] else "–",
            f"{100 * r['window_m2'] / r['area_m2']:.0f}%" if r["window_m2"] and r["area_m2"] else "–",
        ]
        for r in one.facts
        if r["id"] in here
    ]


def _openings(given: Given, one: Design) -> list[Block | None]:
    """Windows and doors by kind and size, and which way the windows face."""
    found = one.openings
    if not found:
        return []
    towards: dict[str, float] = defaultdict(float)
    kinds: dict[tuple, list[Window]] = defaultdict(list)
    for w in found:
        o = w.opening
        if o.kind == "window" and w.outside:
            towards[facing(w.faces)] += o.width_m * o.height_m
        key = (
            o.kind,
            o.width_m,
            o.height_m,
            o.sill_m,
            str(o.construction_id),
            o.frame,
            o.overhang_m,
            o.fin_m,
            w.outside,
        )
        kinds[key].append(w)
    names = {k: c["name"] for k, c in given["constructions"].items()}
    rows = []
    for (kind, width, height, sill, made, frame, over, fin, outside), mine in kinds.items():
        shade = ([f"overhang {over:g} m"] if over else []) + ([f"fins {fin:g} m"] if fin else [])
        about = "" if kind == "window" and outside else ", outside" if outside else ", inside"
        rows.append(
            [
                capital(kind) + about,
                str(len(mine)),
                f"{width:.2f} × {height:.2f} m",
                f"{sill:.2f} m" if sill else "–",
                names.get(made, "")
                + (f", {'uPVC' if frame == 'upvc' else frame} frame" if frame != "none" else ""),
                ", ".join(shade) or "–",
                ", ".join(sorted({facing(w.faces) for w in mine}, key=COMPASS.index)) if outside else "–",
            ]
        )
    total = sum(towards.values())
    faces = [(capital(name), towards[name]) for name in COMPASS if towards[name]]
    return [
        heading("Windows and doors", 3),
        table(
            ["1.1 ", ">0.7 Number", ">1.3 Size", ">0.7 Sill", "2.1 Made of", "1.1 Shading", "1.3 Facing"],
            rows,
            "openings.csv",
        ),
        figure(
            drawing.bars(faces, lambda v: f"{number(v, 1)} m², {100 * v / total:.0f}%", 330),
            "Area of windows to the outside, by the way they face.",
            "Window area by direction",
        )
        if total
        else None,
    ]


def _constructions(given: Given) -> list[Block | None]:
    """What everything is made of, in all designs together."""
    used: dict[str, set[str]] = defaultdict(set)
    for one in given.designs:
        for _, _, room in one.rooms:
            used[str(room.floor_construction_id)].add(one.name)
            used[str(room.roof_construction_id)].add(one.name)
            for wall in room.walls:
                used[str(wall.construction_id)].add(one.name)
                for o in wall.openings:
                    used[str(o.construction_id)].add(one.name)
    if not used:
        return []
    materials, rows = given["materials"], []
    for id, c in sorted(given["constructions"].items(), key=lambda pair: (pair[1]["kind"], pair[1]["name"])):
        if id not in used:
            continue
        layers = ", ".join(
            f"{materials[layer['material_id']]['name'].lower()} {1000 * layer['thickness_m']:g} mm"
            for layer in c["layers"]
        )
        if c["kind"] == "glazing":
            layers = f"solar gain {c['shgc']}, light let through {c['visible_transmittance']}"
        everywhere = len(used[id]) == len(given.designs)
        where = (
            "all designs"
            if everywhere and len(given.designs) > 1
            else ", ".join(d.name for d in given.designs if d.name in used[id])
        )
        rows.append([c["name"], capital(layers), f"{c['u_value']:.2f}", where])
    return [
        heading("Material schedule"),
        table(["1.6 Construction", "2.6 Layers, from outside in", ">0.8 U, W/(m²K)", "1.1 Used in"], rows),
        paragraph(
            "U is the heat that passes through one square metre for each degree of difference. "
            "Quantities are in "
            "the comparison, and the properties of each material are in the appendix.",
            True,
        ),
    ]


# The climate


def _other(run: dict[str, Any]) -> str:
    return "" if run["compared"] else " Made under other conditions than the rest, so don't compare it."


def climate(given: Given) -> dict[str, Any]:
    blocks = [*_shadows(given), *_daylight(given), *_heat(given), *_outdoors(given)]
    return chapter(
        "Climate performance", "How the designs do in the sun, the light and the heat of this place.", blocks
    )


def _study(given: Given, study: str) -> list[Block | None]:
    """The heading of a study and what it is, or that there is none."""
    words = report_words.STUDIES[study]
    start: list[Block | None] = [heading(words["title"])]
    if not given.of(study):
        return [*start, paragraph("Not calculated for these designs.")]
    return [*start, paragraph(words["method"], sticky=True)]


def _shadows(given: Given) -> list[Block | None]:
    blocks, runs = _study(given, "solar"), given.of("solar")
    maps = [(one, run, found) for one, run in runs if (found := given.map(run, "surfaces.json"))]
    ground = [
        (one, run, found["frames"], [s for s in found["surfaces"] if s["kind"] == "ground"])
        for one, run, found in maps
    ]
    ground = [row for row in ground if row[3]]
    if ground:
        most = max(
            v for _, _, _, grids in ground for g in grids for f in g["values"] for v in f if v is not None
        )
        stops = [0, max(1, math.ceil(most)) / 2, max(1, math.ceil(most))]
        figures = []
        for one, run, frames, grids in ground:
            for n in sorted({0, len(frames) - 1}):
                size = max(grids[0]["cell_u"], grids[0]["cell_v"])
                drawn = drawing.ground_map(
                    grids, n, drawing.SUN_RAMP, stops, given.plot, one.scene, given.thickness, HALF, 230
                )
                text = (
                    f"{one.name}, {day(date.fromisoformat(frames[n]))}. Cells of {size:.2g} m.{_other(run)}"
                )
                figures.append(figure(drawn, text, f"Hours of direct sun on the ground, {one.name}"))
        blocks += [
            heading("Direct sun on the ground", 3),
            _legend(drawing.SUN_RAMP, stops, "h a day", "Hours of direct sun in the day"),
            side_by_side(figures),
        ]
    rows = []
    for one, run in runs:
        for frame in run["summary"]["frames"]:
            cells = [
                frame.get(k)
                for k in (
                    "ground_mean_h",
                    "roof_mean_h",
                    "wall_mean_h",
                    "garden_shaded_percent",
                    "parking_shaded_percent",
                )
            ]
            rows.append(
                [
                    one.name,
                    day(date.fromisoformat(frame["label"])),
                    number(frame["possible_h"], 1),
                    *(number(c, 1) for c in cells[:3]),
                    *("–" if c is None else f"{number(c, 0)}%" for c in cells[3:]),
                ]
            )
    if rows:
        blocks += [
            table(
                [
                    "1.5 Design",
                    "1.3 Day",
                    ">0.8 Sun is up, h",
                    ">0.8 Ground, h",
                    ">0.8 Roofs, h",
                    ">0.8 Walls, h",
                    ">0.9 Garden in shade",
                    ">0.9 Parking in shade",
                ],
                rows,
            ),
            paragraph(
                "Average hours of direct sun under a clear sky, and the share of possible sun kept off.", True
            ),
        ]
    return blocks


def _legend(ramp: drawing.Ramp, stops: Sequence[float], unit: str, title: str) -> Block:
    return figure(drawing.scale_bar(ramp, stops, unit), "", title) | {"title": title}


def _daylight(given: Given) -> list[Block | None]:
    blocks = _study(given, "daylight")
    figures: list[Block] = []
    stops = [0, 25, 50, 75, 100]
    for one, run in given.of("daylight"):
        found = given.map(run, "surfaces.json")
        if found is None:
            continue
        mine = {s["object_id"]: s for s in found["surfaces"]}
        for building in one.scene.buildings:
            for storey in building.storeys:
                grids = [mine[r.id] for r in storey.rooms if r.id in mine]
                if not grids or len(figures) == MOST_ROOM_MAPS:
                    continue
                drawn = drawing.room_map(
                    building, storey, grids, drawing.LIGHT_RAMP, stops, given.thickness, HALF, 210
                )
                size = max(max(g["cell_u"], g["cell_v"]) for g in grids)
                where = one.place(building, storey)
                text = f"{one.name}, {where}. Cells of {size:.2g} m.{_other(run)}"
                figures.append(figure(drawn, text, f"Enough daylight, {one.name}, {where}"))
    if figures:
        blocks += [
            _legend(
                drawing.LIGHT_RAMP,
                stops,
                "% of working hours",
                "Working hours of the year with 300 lux or more from daylight alone",
            ),
            side_by_side(figures),
        ]
    rows = [
        [
            one.name,
            room["name"],
            f"{number(room['area_m2'], 1)} m²",
            f"{number(room['sda_percent'], 0)}%",
            f"{number(room['ase_percent'], 0)}%",
            f"{number(room['useful_mean'], 0)}%",
        ]
        for one, run in given.of("daylight")
        for room in run["summary"]["frames"][0]["rooms"]
    ]
    if rows:
        blocks += [
            table(
                [
                    "1.6 Design",
                    "1.6 Room",
                    ">0.8 Area",
                    ">1.1 Floor with enough daylight",
                    ">1.1 Floor with too much sun",
                    ">1.1 Time with useful daylight",
                ],
                rows,
                "room_daylight.csv",
            ),
            paragraph(
                "Enough: 300 lux for at least half the working hours (sDA 300/50%). Too much sun: "
                "more than 250 "
                "working hours a year above 1,000 lux straight from the sun (ASE 1000/250). Useful: 300 to "
                "3,000 lux. Grey in the maps is walls, and rooms that weren't studied are white.",
                True,
            ),
        ]
    return blocks


def _heat(given: Given) -> list[Block | None]:
    blocks, runs = _study(given, "energy"), given.of("energy")
    if not runs:
        return blocks
    limit = runs[0][1]["settings"]["too_hot_c"]
    top = max(
        sum(m[k] for k in ("hvac_electricity_kwh", "lighting_kwh", "equipment_kwh"))
        for _, run in runs
        for m in run["summary"]["months"]
    )
    figures = []
    for one, run in runs:
        months = run["summary"]["months"]
        series = [
            ("Cooling and heating", drawing.TEAL, [m["hvac_electricity_kwh"] for m in months]),
            ("Lights", "#84939a", [m["lighting_kwh"] for m in months]),
            ("Equipment", "#c5d0d0", [m["equipment_kwh"] for m in months]),
        ]
        drawn = drawing.stacked([MONTHS[m["month"] - 1][0] for m in months], series, "kWh", HALF, 150, top)
        total = number(run["summary"]["electricity_kwh"], 0)
        text = f"{one.name}: {total} kWh in the year.{_other(run)}"
        figures.append(figure(drawn, text, f"Electricity by month, {one.name}"))
    rows = [
        [
            one.name,
            r["name"],
            number(r["hottest_c"], 1),
            number(r["coldest_c"], 1),
            f"{number(r['hot_hours_in_use'], 0)} of {number(r['hours_in_use'], 0)}",
            number(r["cooling_kwh"], 0),
            number(r["heating_kwh"], 0),
        ]
        for one, run in runs
        for r in run["summary"]["rooms"]
    ]
    return [
        *blocks,
        heading("Electricity through the year", 3),
        side_by_side(figures),
        heading("Heat in each room", 3),
        table(
            [
                "1.5 Design",
                "1.5 Room",
                ">0.8 Hottest, °C",
                ">0.8 Coldest, °C",
                ">1.3 Hours too hot while in use",
                ">0.9 Cooling, kWh",
                ">0.9 Heating, kWh",
            ],
            rows,
            "room_heat.csv",
        ),
        paragraph(
            f"Temperatures are operative ones: the average of the air and the surfaces around you. "
            "Too hot is above "
            f"{limit:g} °C, a limit chosen for this study and not a comfort standard. Cooling is the "
            "heat taken out, "
            "which is more than the electricity it takes.",
            True,
        ),
    ]


def _outdoors(given: Given) -> list[Block | None]:
    blocks, runs = _study(given, "outdoor"), given.of("outdoor")
    for name, title, unit, pick in (
        ("utci.json", "How hot it feels in the hottest hour (UTCI)", "°C", True),
        (
            "strong_heat_stress.json",
            "Hours of strong heat stress in the day (UTCI of 32 °C or more)",
            "h",
            False,
        ),
    ):
        maps = []
        for one, run in runs:
            if found := given.map(run, name):
                hour = found["frames"].index(run["summary"]["hottest"]["starts_at"]) if pick else 0
                maps.append((one, run, found, hour))
        values = [v for _, _, m, n in maps for g in m["surfaces"] for v in g["values"][n] if v is not None]
        if not values:
            continue
        figures = []
        # A count of hours starts at none, or an hour's difference would look like the whole scale.
        stops = drawing.even_stops(min(values) if pick else 0, max(values))
        for one, run, found, n in maps:
            drawn = drawing.ground_map(
                found["surfaces"],
                n,
                drawing.HEAT_RAMP,
                stops,
                given.plot,
                one.scene,
                given.thickness,
                HALF,
                230,
            )
            label = found["frames"][n]
            when = day(date.fromisoformat(label[:10])) + (
                f", from {label[11:16]} for an hour" if pick else ""
            )
            text = f"{one.name}, {when}. Cells of {found['surfaces'][0]['cell_u']:.2g} m.{_other(run)}"
            figures.append(figure(drawn, text, f"{title}, {one.name}"))
        blocks += [_legend(drawing.HEAT_RAMP, stops, unit, title), side_by_side(figures)]
    for one, run in runs[:1]:
        hours = run["summary"]["hours"]
        chart = drawing.lines(
            [h["starts_at"][11:16] for h in hours],
            [
                ("How hot it feels", "#7b2a5d", [h["utci_mean_c"] for h in hours]),
                ("Air", drawing.GREY, [h["air_c"] for h in hours]),
            ],
            ("", [h["utci_lowest_c"] for h in hours], [h["utci_highest_c"] for h in hours]),
            "°C",
            drawing.WIDE,
        )
        text = f"The day on the ground of {one.name}. The band runs from the coolest spot to the hottest."
        blocks.append(figure(chart, text, f"Heat through the day, {one.name}"))
    rows = [
        [
            one.name,
            day(date.fromisoformat(run["summary"]["date"])),
            number(run["summary"]["hottest"]["air_c"], 1),
            number(run["summary"]["hottest"]["utci_mean_c"], 1),
            number(run["summary"]["strong_heat_stress_mean_h"], 1),
        ]
        for one, run in runs
    ]
    if rows:
        blocks += [
            table(
                [
                    "1.6 Design",
                    "1.3 Day",
                    ">1.2 Air in the hottest hour, °C",
                    ">1.1 Feels like, °C UTCI",
                    ">1.1 Strong heat stress, h",
                ],
                rows,
            ),
            paragraph(
                "Averages over the open ground. UTCI steps: 26 to 32 °C is moderate heat stress, 32 "
                "to 38 °C strong, "
                "38 to 46 °C very strong, and above that extreme.",
                True,
            ),
        ]
    return blocks


# Comparing


def compare(given: Given) -> dict[str, Any]:
    comparison = given["comparison"]
    blocks: list[Block | None] = [paragraph(verdict(given))]
    charts = []
    for key in ("electricity_kwh_m2", "hot_hours", "enough_daylight", "strong_heat_h", "shade", "build_cost"):
        m = next((m for m in given.measures if m["key"] == key), None)
        if m and all(v is not None for v in m["values"]):
            pairs = [(d.name, v) for d, v in zip(given.designs, m["values"], strict=True)]
            drawn = drawing.bars(pairs, lambda v: number(v), HALF, drawing.TEAL)
            better = {"less": "Less is better", "more": "More is better"}.get(m["better"], "")
            unit = f", {m['unit']}" if m["unit"] else ""
            charts.append(figure(drawn, f"{m['label']}{unit}. {better}.", m["label"]))
    blocks.append(side_by_side(charts))
    first = given.designs[0]
    for n, one in enumerate(given.designs[1:], 1):
        sides = weigh(given, n)
        blocks += [
            heading(f"{one.name} against {first.name}"),
            *(
                block
                for title, items in (
                    ("What differs", differences(given, n)),
                    ("Better", sides["better"]),
                    ("Worse", sides["worse"]),
                    ("About the same", sides["same"]),
                )
                if items
                for block in (heading(title, 3), bullets(items))
            ),
        ]
    blocks += [*_limits(given), *_costs(given), *_conditions(given)]
    return chapter("Design comparison", "What sets the designs apart, and at what cost.", blocks) | {
        "goals": comparison["goals"]
    }


def differences(given: Given, n: int) -> list[str]:
    """What there is more or less of than in the first design."""
    before, after = (given["comparison"]["designs"][k]["amounts"] for k in (0, n))
    mine, theirs = ({i["key"]: i for i in a["items"]} for a in (before, after))
    said = []
    for key in sorted(mine.keys() | theirs.keys(), key=lambda k: (theirs.get(k) or mine[k])["name"]):
        item = theirs.get(key) or mine[key]
        was, now = (side[key]["amount"] if key in side else 0 for side in (mine, theirs))
        if abs(was - now) > max(SAME * max(was, now), 0.05):
            unit = "" if item["unit"] == "each" else " m²"
            old = f"{number(was)}{unit}" if was else "none"
            said.append(
                f"{item['name']}: {number(now)}{unit} instead of {old}"
                if now
                else f"No {item['name'].lower()}, instead of {old}"
            )
    if abs(before["floor_m2"] - after["floor_m2"]) > SAME * before["floor_m2"]:
        said.insert(
            0, f"Floor area: {number(after['floor_m2'])} m² instead of {number(before['floor_m2'])} m²"
        )
    return said


def weigh(given: Given, n: int) -> dict[str, list[str]]:
    """What one design does better and worse than the first, where that isn't a matter of taste."""
    sides: dict[str, list[str]] = {"better": [], "worse": [], "same": []}
    for m in given.measures:
        was, now = m["values"][0], m["values"][n]
        if was is None or now is None or m["better"] is None:
            continue
        if abs(was - now) <= SAME * max(abs(was), abs(now)):
            sides["same"].append(m["label"])
            continue
        share = f" ({_change(was, now, m['unit'])})" if was else ""
        text = f"{m['label']}: {amount(now, m['unit'])} instead of {amount(was, m['unit'])}{share}"
        sides["better" if (now < was) == (m["better"] == "less") else "worse"].append(text)
    if sides["same"]:
        sides["same"] = [listed([sides["same"][0], *(s[0].lower() + s[1:] for s in sides["same"][1:])])]
    return sides


def _change(was: float, now: float, unit: str) -> str:
    """As a percentage, except where that means nothing: 40 °C is not twice as hot as 20 °C."""
    less = now < was
    if unit == "°C":
        return f"{number(abs(now - was), 1)} °C {'lower' if less else 'higher'}"
    if unit == "%":
        return f"{number(abs(now - was), 1)} percentage points {'less' if less else 'more'}"
    return f"{number(100 * abs(now - was) / abs(was), 0)}% {'less' if less else 'more'}"


def _limits(given: Given) -> list[Block | None]:
    found = [d["limits"] for d in given["comparison"]["designs"]]
    if not found[0]:
        return []
    rows = []
    for checks in zip(*found, strict=True):
        cells = []
        for c in checks:
            kept = "Not known" if c["kept"] is None else "Yes" if c["kept"] else "No"
            where = f", {c['where']}" if c["where"] and c["kept"] is False else ""
            cells.append(kept if c["value"] is None else f"{kept}: {number(c['value'])}{where}")
        rows.append([checks[0]["label"], number(checks[0]["limit"]), *cells])
    return [
        heading("Limits set for this project"),
        table(["2 Limit", ">0.9 ", *(f"1.2 {d.name}" for d in given.designs)], rows),
        paragraph(
            "People in the project chose these limits. They are not a check against building rules.", True
        ),
    ]


def _costs(given: Given) -> list[Block | None]:
    comparison = given["comparison"]
    settings, currency = comparison["settings"], comparison["settings"]["currency"]
    prices = settings["prices"]
    items: dict[str, dict[str, Any]] = {}
    for one in comparison["designs"]:
        items |= {i["key"]: i for i in one["amounts"]["items"]}
    if not any(prices.get(k, {}).get("build") is not None for k in items):
        return [heading("Costs"), paragraph("No prices were entered, so nothing is said about cost.")]
    rows = []
    for key, item in sorted(items.items(), key=lambda pair: pair[1]["name"]):
        price = prices.get(key, {}).get("build")
        there = [
            next((i["amount"] for i in d["amounts"]["items"] if i["key"] == key), 0)
            for d in comparison["designs"]
        ]
        unit = "" if item["unit"] == "each" else " m²"
        rows.append(
            [
                item["name"],
                "no price" if price is None else f"{number(price)}{' for each' if not unit else ' a m²'}",
                *(f"{number(n)}{unit}" if n else "–" for n in there),
            ]
        )
    totals = [d["cost"]["build"] for d in comparison["designs"]]
    rows.append(
        [f"**Total, {currency}**", "", *(f"**{'not known' if t is None else number(t, 0)}**" for t in totals)]
    )
    lacking = sorted({name for d in comparison["designs"] for name in d["cost"]["missing"]})
    power = settings.get("electricity_price")
    upkeep = [
        f"{items[k]['name'].lower()} {number(prices[k]['upkeep'])}"
        for k in sorted(items)
        if prices.get(k, {}).get("upkeep") is not None
    ]
    return [
        heading("Costs"),
        table(
            ["2.2 ", f">1.2 Price, {currency}", *(f">1.1 {d.name}" for d in given.designs)], rows, bold=True
        ),
        bullets(
            [
                "People in the project entered every price. None comes from a price list.",
                "Columns, foundations, plumbing, wiring, machines, site work, fees and taxes are not "
                "in the total.",
                *(
                    [f"A total is not known while something has no price: {listed(lacking)}."]
                    if lacking
                    else []
                ),
                *(
                    [f"Electricity is taken at {number(power, 2)} {currency} for each kWh."]
                    if power is not None
                    else []
                ),
                *([f"Upkeep each year, {currency}, is counted for: {listed(upkeep)}."] if upkeep else []),
            ]
        ),
    ]


def _conditions(given: Given) -> list[Block | None]:
    said = []
    for study in given["comparison"]["studies"]:
        used = [d.name for d, r in zip(given.designs, study["runs"], strict=True) if r["state"] == "used"]
        title = report_words.STUDIES[study["study"]]["title"]
        if len(used) > 1:
            said.append(f"{title}: {listed(used)} were calculated under exactly the same conditions.")
        for one, r in zip(given.designs, study["runs"], strict=True):
            if r["state"] == "other_conditions":
                said.append(
                    f"{title}: {one.name} is not compared, because of its {listed(r['differs'])}."
                    if r["differs"]
                    else f"{title}: {one.name} is not compared."
                )
    return [heading("Equal conditions"), bullets(said)] if said else []


# The appendix


def appendix(given: Given) -> dict[str, Any]:
    studied = [s for s in report_words.STUDIES if given.of(s)]
    return chapter(
        "Appendix: how these results were made",
        "Everything needed to judge or repeat them.",
        [
            heading("Where the data comes from"),
            _sources(given),
            *_simulations(given, studied),
            *_materials(given),
            *(b for s in studied for b in _method(given, s)),
            heading("What applies to everything here"),
            bullets(report_words.LIMITS),
            heading("What the words mean"),
            table(["1.6 ", "1 Unit", "2.6 Meaning"], report_words.VARIABLES),
            heading("Making this report again"),
            paragraph(
                "The project may change, but what this report was made from is kept. From the same "
                "input, the same version "
                "of the program writes exactly the same file."
            ),
            facts(
                [
                    ("Input, SHA-256", given.sha256),
                    ("Written by", f"{NAME} {VERSION}"),
                    ("Made", f"{given.when(given['report']['made_at'])}, by {given['report']['made_by']}"),
                ]
            ),
        ],
    )


def _sources(given: Given) -> Block | None:
    rows: list[list[str]] = [
        [
            f"Design: {d.name}",
            f"Version {d.data['revision']}, drawn by people in this project",
            "Entered by people",
        ]
        for d in given.designs
    ]
    if given["site"]:
        rows.append(["Plot", report_words.PLOT[given["site"]["origin"]], "Entered by people"])
        kinds: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for f in given["site"]["features"]:
            kinds[f["source"], f["licence"]].append(f)
        for (source, licence), found in sorted(kinds.items()):
            names = sorted({report_words.SURROUNDINGS[f["kind"]].lower() for f in found})
            when = given.when(max(f["acquired_at"] for f in found))
            rows.append([capital(listed(names)), f"{source}, {when}", licence or "Entered by people"])
    for w in given["weather_years"]:
        origin = {"modelled": "Modelled, not measured at the site", "user_supplied": "File from a user"}[
            w["origin"]
        ]
        rows.append([f"Weather: {w['name']}", f"{w['source']}. {origin}", w["licence"] or "Not stated"])
    rows += [
        ["Material properties", source, ""]
        for source in sorted({m["source"] for m in given["materials"].values() if m["source"]})
    ]
    return table(["1.3 ", "2.4 Source", "1.9 Licence or origin"], rows)


def setting(key: str, value: Any) -> str:
    if value is None:
        return {"windows_ach": "never opened", "date": "the hottest day of the weather"}.get(key, "not set")
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(day(date.fromisoformat(v)) if key == "dates" else str(v) for v in value)
    if isinstance(value, dict):
        return "; ".join(f"{k} {_hours(v) if key == 'hours' else v}" for k, v in sorted(value.items()))
    units = {
        "too_hot_c": "°C",
        "cell_m": "m",
        "ground_margin_m": "m",
        "plane_m": "m above the floor",
        "step_minutes": "minutes",
        "windows_ach": "air changes an hour",
    }
    if isinstance(value, float):
        value = f"{value:g}"
    shown = f"{value}:00" if key in ("occupied_from", "occupied_to") else str(value).replace("_", " ")
    return f"{shown} {units[key]}" if key in units else shown


def _hours(of: dict[str, Any]) -> str:
    (start, end), every = of["people"], of.get("every_day", True)
    return f"{start}:00 to {end}:00{'' if every else ' on working days'}"


def _simulations(given: Given, studied: list[str]) -> list[Block | None]:
    if not studied:
        return []
    rows = [
        [
            given.designs[r["design"]].name,
            report_words.STUDIES[r["study"]]["title"],
            f"{r['engine_name']} {r['engine_version']}",
            given.when(r["finished_at"]),
            r["input_sha256"][:16],
        ]
        for r in given["runs"]
    ]
    weather = {w["id"]: w["name"] for w in given["weather_years"]}
    blocks: list[Block | None] = [
        heading("Simulations"),
        table(
            ["1.2 Design", "1.1 Study", "2 Program", "1.1 Finished", "1.1 Input, SHA-256"], rows, "runs.csv"
        ),
        paragraph(
            "The input of a run holds the geometry, materials, weather and settings it used. Its "
            "checksum is given in "
            "full in runs.csv.",
            True,
        ),
    ]
    for study in studied:
        run = next((r for _, r in given.of(study) if r["compared"]), given.of(study)[0][1])
        asked = dict(run["settings"])
        if "hours" in asked:  # of the kinds of room there are
            uses = {room.use.value for one in given.designs for _, _, room in one.rooms}
            asked["hours"] = {use: hours for use, hours in asked["hours"].items() if use in uses}
        rows_ = [
            (capital(SETTINGS[k]), setting(k, v))
            for k, v in asked.items()
            if k in SETTINGS and k not in report_words.HIDDEN
        ]
        if run["weather_id"]:
            rows_.insert(0, ("Weather", weather[run["weather_id"]]))
        if study == "outdoor":
            rows_.insert(1, ("Day", day(date.fromisoformat(run["summary"]["date"]))))
        blocks += [heading(f"Settings: {report_words.STUDIES[study]['title'].lower()}", 3), facts(rows_)]
    return blocks


def _materials(given: Given) -> list[Block | None]:
    def shown(value: float | None) -> str:
        return "–" if value is None else f"{value:,g}"

    rows = [
        [
            m["name"],
            *(
                shown(m[k])
                for k in (
                    "conductivity",
                    "density",
                    "specific_heat",
                    "solar_absorptance",
                    "thermal_emittance",
                )
            ),
        ]
        for m in sorted(given["materials"].values(), key=lambda m: m["name"])
    ]
    return (
        [
            heading("Material properties"),
            table(
                [
                    "2 Material",
                    ">1 Conducts heat, W/(m K)",
                    ">1 Density, kg/m³",
                    ">1 Stores heat, J/(kg K)",
                    ">0.9 Sun absorbed",
                    ">0.9 Heat radiated",
                ],
                rows,
                "materials.csv",
            ),
        ]
        if rows
        else []
    )


def _method(given: Given, study: str) -> list[Block | None]:
    words, runs = report_words.STUDIES[study], given.of(study)
    assumed = list(dict.fromkeys(a for _, r in runs for a in r["assumptions"]))
    warned: dict[str, list[str]] = defaultdict(list)
    for one, r in runs:
        for text in r["warnings"]:
            warned[text].append(one.name)
    return [
        heading(f"{words['title']}: method and limits"),
        paragraph(words["method"]),
        table(["2 What was checked", "1.5 Result"], words["checks"]),
        paragraph(f"How sure: {words['uncertainty'][0].lower()}{words['uncertainty'][1:]}"),
        *([heading("Assumed", 3), bullets(assumed)] if assumed else []),
        *(
            [
                heading("Said by the program", 3),
                bullets([t if len(d) == len(runs) else f"{t} ({listed(d)})" for t, d in warned.items()]),
            ]
            if warned
            else []
        ),
        heading("Limits", 3),
        bullets(words["limits"]),
    ]


# The files


def breakable(value: Any) -> Any:
    """Long words get places to break, or a name without spaces would run off the page. Checksums fit."""
    if isinstance(value, dict):
        return {k: v if k == "svg" else breakable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [breakable(v) for v in value]
    if not isinstance(value, str):
        return value
    return re.sub(r"\S{25,}", lambda m: m[0] if re.fullmatch("[0-9a-f]{64}", m[0]) else _broken(m[0]), value)


def _broken(word: str) -> str:
    out, since = "", 0
    for letter in word:
        # Not before a mark that belongs to the letter in front of it, or after one that joins two
        joined = unicodedata.category(letter).startswith("M") or unicodedata.combining(out[-1:] or "a") == 9
        if since >= 6 and not joined:
            out, since = out + "\u200b", 0
        out, since = out + letter, since + 1
    return out


def typeset(given: Given, chapters: list[dict[str, Any]], out: Path) -> int:
    report, main = given["report"], given.designs[0]
    hero = drawing.view(main.scene, given.colours, given.thickness, 135, 510, 330, drawing.NIGHT)
    made = datetime.fromisoformat(report["made_at"])
    book = {
        "title": report["title"],
        "made": [made.year, made.month, made.day],
        "author": report["organization"],
        "cover": {
            "hero": hero.drawn() if main.scene.buildings else None,
            "facts": [
                [k, v]
                for k, v in (
                    ("Project", given["project"]["name"]),
                    ("Prepared for", report["prepared_for"]),
                    ("Prepared by", f"{report['made_by']}, {report['organization']}"),
                    ("Date", given.when(report["made_at"])),
                    ("Designs", listed([d.name for d in given.designs])),
                )
                if v
            ],
        },
        "chapters": chapters,
        "width": drawing.WIDE,
    }
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        (folder / "book.json").write_text(json.dumps(breakable(book)))
        (folder / "report.typ").write_text((FILES / "report.typ").read_text())
        compiler = typst.Compiler(
            folder / "report.typ", root=folder, font_paths=[FILES], ignore_system_fonts=True
        )
        compiler.compile(output=out)
        return int(json.loads(compiler.query("<pages>", field="value", one=True)))


README = """Data of the report "{title}", made on {made} from the project "{project}".

Every value here is what the report was made from. Results are simulated, not measured.
runs.csv says which program and version gave each result, from what input, and how far it has been checked.
Empty cells mean that something wasn't calculated or isn't known. They don't mean zero.

{files}

Input of the report, SHA-256: {sha256}
"""


def bundle(given: Given, out: Path) -> None:
    """The numbers as CSV files. Dates and order are fixed, so that the same input gives the same file."""
    files: dict[str, tuple[str, list[str], list[list[Any]]]] = {}

    def add(name: str, about: str, columns: list[str], rows: list[list[Any]]) -> None:
        if rows:
            files[name] = (about, columns, rows)

    comparison, names = given["comparison"], [d.name for d in given.designs]
    add(
        "comparison.csv",
        "Every measure, one column for each design.",
        ["measure", "unit", "better", *names],
        [[m["label"], m["unit"], m["better"] or "", *m["values"]] for m in given.measures],
    )
    add(
        "quantities.csv",
        "What each design contains, with the prices entered.",
        ["design", "item", "unit", "amount", "price", "currency"],
        [
            [
                d.name,
                i["name"],
                i["unit"],
                i["amount"],
                comparison["settings"]["prices"].get(i["key"], {}).get("build"),
                comparison["settings"]["currency"],
            ]
            for d, c in zip(given.designs, comparison["designs"], strict=True)
            for i in c["amounts"]["items"]
        ],
    )
    keys = [
        "building",
        "storey",
        "number",
        "name",
        "use",
        "longer_m",
        "shorter_m",
        "height_m",
        "area_m2",
        "volume_m3",
        "window_m2",
    ]
    add(
        "rooms.csv",
        "Rooms with their clear sizes in metres.",
        ["design", *keys],
        [
            [d.name, *(round(r[k], 3) if isinstance(r[k], float) else r[k] for k in keys)]
            for d in given.designs
            for r in d.facts
        ],
    )
    built = {k: c["name"] for k, c in given["constructions"].items()}
    add(
        "openings.csv",
        "Windows and doors. Directions are clockwise from true north.",
        [
            "design",
            "building",
            "storey",
            "room",
            "kind",
            "outside",
            "faces_deg",
            "width_m",
            "height_m",
            "sill_m",
            "construction",
            "frame",
            "overhang_m",
            "fin_m",
        ],
        [
            [
                d.name,
                w.building.name,
                w.storey.name,
                w.room.name,
                w.opening.kind.value,
                "yes" if w.outside else "no",
                round(w.faces, 1),
                w.opening.width_m,
                w.opening.height_m,
                w.opening.sill_m,
                built.get(str(w.opening.construction_id), ""),
                w.opening.frame.value,
                w.opening.overhang_m,
                w.opening.fin_m,
            ]
            for d in given.designs
            for w in d.openings
        ],
    )
    materials = given["materials"]
    add(
        "constructions.csv",
        "The layers of each construction, from outside to inside.",
        [
            "construction",
            "kind",
            "u_value_w_m2k",
            "shgc",
            "visible_transmittance",
            "layer",
            "material",
            "thickness_m",
            "source",
        ],
        [
            [
                c["name"],
                c["kind"],
                c["u_value"],
                c["shgc"],
                c["visible_transmittance"],
                n or "",
                materials[layer["material_id"]]["name"] if layer else "",
                layer["thickness_m"] if layer else "",
                c["source"],
            ]
            for c in given["constructions"].values()
            for n, layer in ([(n, x) for n, x in enumerate(c["layers"], 1)] or [(0, None)])
        ],
    )
    wanted = [
        "name",
        "category",
        "conductivity",
        "density",
        "specific_heat",
        "thermal_resistance",
        "solar_absorptance",
        "thermal_emittance",
        "source",
    ]
    add(
        "materials.csv",
        "Properties of the materials used, in SI units.",
        wanted,
        [[m[k] for k in wanted] for m in materials.values()],
    )
    if given["site"]:
        about = [
            "kind",
            "name",
            "height_m",
            "height_source",
            "width_m",
            "elevation_m",
            "origin",
            "source",
            "licence",
            "acquired_at",
        ]
        add(
            "surroundings.csv",
            "What is around the plot.",
            about,
            [[f[k] for k in about] for f in given["site"]["features"]],
        )

    def rows_of(
        study: str, find: Callable[[dict[str, Any]], list[dict[str, Any]]]
    ) -> tuple[list[str], list[list[Any]]]:
        found = [(d.name, row) for d, run in given.of(study) for row in find(run["summary"])]
        # What names a row comes first. The database doesn't keep the order the engine gave.
        first = ("label", "month", "starts_at", "building", "storey", "name")
        some = dict.fromkeys(k for _, row in found for k, v in row.items() if not isinstance(v, list | dict))
        columns = sorted(some, key=lambda k: (first.index(k) if k in first else len(first), k))
        titles = ["date" if k == "label" else k for k in columns]
        return ["design", *titles], [[name, *(row.get(k) for k in columns)] for name, row in found]

    for name, about_, study, find in (
        ("room_heat.csv", "Heat in each room through the year.", "energy", lambda s: s["rooms"]),
        ("months.csv", "Energy of each month.", "energy", lambda s: s["months"]),
        ("room_daylight.csv", "Daylight in each room.", "daylight", lambda s: s["frames"][0]["rooms"]),
        ("outdoor_hours.csv", "Heat outdoors, hour by hour.", "outdoor", lambda s: s["hours"]),
        (
            "sun_days.csv",
            "Hours of direct sun and shade on each day studied.",
            "solar",
            lambda s: s["frames"],
        ),
    ):
        add(name, about_, *rows_of(study, find))
    add(
        "runs.csv",
        "The simulations behind the results.",
        [
            "design",
            "study",
            "run",
            "program",
            "version",
            "checked",
            "compared",
            "finished_at",
            "input_sha256",
            "settings",
            "assumptions",
            "warnings",
        ],
        [
            [
                given.designs[r["design"]].name,
                r["study"],
                r["id"],
                r["engine_name"],
                r["engine_version"],
                r["validation"],
                "yes" if r["compared"] else "no",
                r["finished_at"],
                r["input_sha256"],
                json.dumps(r["settings"]),
                " ".join(r["assumptions"]),
                " ".join(r["warnings"]),
            ]
            for r in given["runs"]
        ],
    )

    about_files = "\n".join(f"{name}: {about}" for name, (about, _, _) in files.items())
    readme = README.format(
        title=given["report"]["title"],
        made=given.when(given["report"]["made_at"]),
        project=given["project"]["name"],
        files=about_files,
        sha256=given.sha256,
    )
    with zipfile.ZipFile(out, "w") as bag:

        def put(name: str, content: str) -> None:
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            bag.writestr(info, content)

        put("README.txt", readme)
        for name, (_, columns, rows) in files.items():
            written = io.StringIO()
            tables.write_to(written, columns, rows)
            put(name, written.getvalue())
