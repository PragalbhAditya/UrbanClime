"""Where cached inputs and model runs live. The real-mode cache key = hash(AOI, grid, dataset versions, settings)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from core.config import data_dir
from core.datasets import DATASET_VERSION, DATASETS


def cache_key(cfg: dict) -> str:
    payload = {"aoi": cfg["aoi"], "gee": cfg["gee"], "dates": cfg["dates"], "version": DATASET_VERSION,
               "ids": {k: v["ids"] for k, v in DATASETS.items()}}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]


def cache_dir(cfg: dict) -> Path:
    if cfg["mode"] == "sample":
        return data_dir(cfg) / "cache" / "sample"
    return data_dir(cfg) / "cache" / "real" / cache_key(cfg)


def runs_dir(cfg: dict) -> Path:
    if cfg.get("place"):
        return data_dir(cfg) / "runs" / "places" / cfg["place"]
    return data_dir(cfg) / "runs" / cfg["mode"]


def ground_dir(cfg: dict) -> Path:
    return data_dir(cfg) / "ground"


def read_index(cfg: dict) -> dict:
    """The cache index: {data_source, static, scenes: [...], days: [...]}. Raises FileNotFoundError if absent."""
    return json.loads((cache_dir(cfg) / "index.json").read_text())
