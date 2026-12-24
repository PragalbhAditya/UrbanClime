"""Shapes on the map: GeoJSON in longitude and latitude (EPSG:4326) outside, PostGIS geometry inside."""

import json
import math
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import func, text
from sqlalchemy.orm import Session
from sqlalchemy.types import UserDefinedType

MAX_POINTS = 2000
MIN_AREA_M2 = 1
MAX_AREA_M2 = 100_000_000  # 100 square kilometres


class Geometry(UserDefinedType):
    """A PostGIS column that reads and writes GeoJSON dictionaries."""

    cache_ok = True

    def __init__(self, kind: str = "Geometry", srid: str = "4326"):
        self.kind, self.srid = kind, srid

    def get_col_spec(self, **_: Any) -> str:
        return f"geometry({self.kind},{self.srid})"

    def bind_expression(self, bindvalue):
        return func.ST_GeomFromGeoJSON(bindvalue, type_=self)

    def column_expression(self, col):
        return func.ST_AsGeoJSON(col, 9, type_=self)  # nine decimals is a tenth of a millimetre

    def bind_processor(self, dialect):
        return lambda value: None if value is None else json.dumps(value)

    def result_processor(self, dialect, coltype):
        return lambda value: None if value is None else json.loads(value)


def _position(point: list[float]) -> list[float]:
    longitude, latitude = point[0], point[1]
    if not (math.isfinite(longitude) and math.isfinite(latitude)):
        raise ValueError("coordinates must be numbers")
    if abs(longitude) > 180 or abs(latitude) > 90:
        raise ValueError("use longitude and latitude in degrees (EPSG:4326), in that order")
    return [longitude, latitude]  # a third value would be a height, which plots don't use


Position = Annotated[list[float], Field(min_length=2, max_length=4), AfterValidator(_position)]


def _ring(points: list[list[float]]) -> list[list[float]]:
    if points[0] != points[-1]:
        raise ValueError("the outline isn't closed: its first and last points must match")
    return points


Ring = Annotated[list[Position], Field(min_length=4, max_length=MAX_POINTS), AfterValidator(_ring)]


class Point(BaseModel):
    type: Literal["Point"]
    coordinates: Position


class LineString(BaseModel):
    type: Literal["LineString"]
    coordinates: Annotated[list[Position], Field(min_length=2, max_length=MAX_POINTS)]


class Polygon(BaseModel):
    type: Literal["Polygon"]
    coordinates: Annotated[list[Ring], Field(min_length=1, max_length=50)]


Shape = Annotated[Point | LineString | Polygon, Field(discriminator="type")]


class Side(BaseModel):
    length_m: float
    bearing_deg: float  # clockwise from true north, walking along the side


class Measurements(BaseModel):
    """Computed by PostGIS on the WGS 84 ellipsoid, never from raw degrees."""

    area_m2: float
    perimeter_m: float
    center: list[float]
    sides: list[Side]
    utm_epsg: int


def problem(db: Session, shape: dict[str, Any]) -> str | None:
    """Why this shape can't exist on the ground, or None."""
    reason = db.scalar(text("SELECT ST_IsValidReason(ST_GeomFromGeoJSON(:g))"), {"g": json.dumps(shape)})
    if reason == "Valid Geometry":
        return None
    if "Self-intersection" in reason:
        return "The outline crosses itself. Move the points so that no two sides cross."
    return f"This outline isn't valid: {reason.split('[')[0].strip().lower()}."


def measure(db: Session, polygon: dict[str, Any]) -> Measurements:
    row = db.execute(
        text("""
            WITH plot AS (SELECT ST_GeomFromGeoJSON(:g) AS g)
            SELECT ST_Area(g::geography), ST_Perimeter(g::geography),
                   ST_X(ST_Centroid(g)), ST_Y(ST_Centroid(g))
            FROM plot
        """),
        {"g": json.dumps(polygon)},
    ).one()
    sides = db.execute(
        text("""
            SELECT ST_Length(s.geom::geography),
                   degrees(ST_Azimuth(ST_StartPoint(s.geom)::geography, ST_EndPoint(s.geom)::geography))
            FROM ST_DumpSegments(ST_ExteriorRing(ST_GeomFromGeoJSON(:g))) AS s
            WHERE NOT ST_Equals(ST_StartPoint(s.geom), ST_EndPoint(s.geom))
            ORDER BY s.path
        """),
        {"g": json.dumps(polygon)},
    )
    area, perimeter, longitude, latitude = row
    zone = min(int((longitude + 180) // 6) + 1, 60)
    return Measurements(
        area_m2=area,
        perimeter_m=perimeter,
        center=[longitude, latitude],
        sides=[Side(length_m=length, bearing_deg=bearing % 360) for length, bearing in sides],
        utm_epsg=(32600 if latitude >= 0 else 32700) + zone,
    )


def rectangle(
    db: Session, longitude: float, latitude: float, width_m: float, depth_m: float, bearing_deg: float
) -> dict[str, Any]:
    """A rectangle around a point. Its depth runs along the bearing, clockwise from true north."""
    reach = math.hypot(width_m, depth_m) / 2
    corner = math.degrees(math.atan2(width_m, depth_m))
    corners = []
    for angle in (corner, 180 - corner, 180 + corner, -corner):
        x, y = db.execute(
            text("""
                SELECT ST_X(p), ST_Y(p) FROM (SELECT ST_Project(
                    ST_SetSRID(ST_MakePoint(:x, :y), 4326)::geography, :reach, radians(:angle)
                )::geometry AS p) AS q
            """),
            {"x": longitude, "y": latitude, "reach": reach, "angle": bearing_deg + angle},
        ).one()
        corners.append([round(x, 9), round(y, 9)])
    return {"type": "Polygon", "coordinates": [[*corners, corners[0]]]}
