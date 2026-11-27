"""Typed request/response models (OpenAPI at /docs)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class Polygon(BaseModel):
    type: Literal["Polygon"]
    coordinates: list[list[list[float]]] = Field(..., description="GeoJSON ring(s) of [lon, lat] (EPSG:4326)")


class WhatIfRequest(BaseModel):
    date: str = Field(..., examples=["2025-05-20"])
    type: Literal["trees", "park", "water", "cool_roof"]
    intensity: float = Field(..., ge=0, le=1, description="added canopy / green / water fraction, or share of roofs coated")
    polygon: Polygon
    save: bool = False
    name: str | None = None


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
