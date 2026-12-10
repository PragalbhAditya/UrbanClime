"""Typed request/response models (OpenAPI at /docs)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class Polygon(BaseModel):
    type: Literal["Polygon"]
    coordinates: list[list[list[float]]] = Field(..., max_length=20,
                                                 description="GeoJSON ring(s) of [lon, lat] (EPSG:4326)")

    @field_validator("coordinates")
    @classmethod
    def _limit_vertices(cls, v):
        if sum(len(r) for r in v) > 2000:
            raise ValueError("polygon has more than 2000 vertices")
        return v


class WhatIfRequest(BaseModel):
    date: str = Field(..., examples=["2025-05-20"])
    type: Literal["trees", "park", "water", "cool_roof", "green_roof", "depave", "greening"]
    intensity: float = Field(..., ge=0, le=1, description="added canopy / green / water fraction, or share of roofs coated")
    polygon: Polygon
    save: bool = False
    name: str | None = None


class PlaceRequest(BaseModel):
    bbox: list[float] = Field(..., min_length=4, max_length=4, description="map view [lon_min, lat_min, lon_max, lat_max]",
                              examples=[[85.0, 25.54, 85.26, 25.66]])
    name: str | None = Field(None, max_length=80)


class Error(BaseModel):
    code: str
    message: str
    detail: Any = None


class Health(BaseModel):
    status: str
    mode: str
    data_source: str
    run_id: str | None
    read_only: bool
    ee_configured: bool
    version: str
