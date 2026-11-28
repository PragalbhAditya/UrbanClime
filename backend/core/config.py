"""Load config.yaml (repo root) with environment overrides.

Env overrides: URBANCLIME_MODE, URBANCLIME_READ_ONLY, EE_PROJECT (also read from a root .env file).
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config.yaml"


def _read_dotenv(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _env(name: str, dotenv: dict[str, str]) -> str | None:
    return os.environ.get(name) or dotenv.get(name)


@lru_cache(maxsize=1)
def load_config() -> dict:
    cfg = yaml.safe_load(CONFIG_PATH.read_text())
    dotenv = _read_dotenv(ROOT / ".env")
    if mode := _env("URBANCLIME_MODE", dotenv):
        cfg["mode"] = mode
    if ro := _env("URBANCLIME_READ_ONLY", dotenv):
        cfg["api"]["read_only"] = ro.lower() in ("1", "true", "yes")
    cfg["ee_project"] = _env("EE_PROJECT", dotenv)
    if cfg["mode"] not in ("sample", "real"):
        raise ValueError(f"mode must be 'sample' or 'real', got {cfg['mode']!r}")
    return cfg


_place: dict | None = None     # a map view the API was asked to model; None = the configured AOI (Patna)


def set_place(p: dict | None) -> None:
    """Make the API serve `p` (from pipeline.place) instead of the configured AOI. CLI runs never set this."""
    global _place
    _place = p


def active_place() -> dict | None:
    return _place


def place_config(p: dict) -> dict:
    """Real-mode config for a place: its own AOI, UTM zone, time zone and a quick scene search."""
    cfg = copy.deepcopy(load_config())
    lat = (p["bbox"][1] + p["bbox"][3]) / 2
    cfg.update(mode="real", place=p["id"])
    cfg["aoi"] = {**cfg["aoi"], "name": p["name"], "bbox": p["bbox"], "crs": p["crs"], "tz": p["tz"]}
    # warm half of the year by hemisphere; the clearest few scenes only (minutes, not the full Patna search)
    cfg["dates"] = {**cfg["dates"], "calibration_months": [4, 5, 6, 7, 8, 9] if lat >= 0 else [10, 11, 12, 1, 2, 3],
                    "max_scenes": 3, "quick": True, "run_extra": []}
    if p.get("overpass_local"):
        cfg["model"]["overpass_ist"] = p["overpass_local"]
    return cfg


def config_for(mode: str | None = None) -> dict:
    """A copy of the config with the mode forced (CLI --mode). An active place (API only) replaces real mode."""
    if _place and mode in (None, "real"):
        return place_config(_place)
    cfg = copy.deepcopy(load_config())
    if mode:
        cfg["mode"] = mode
    return cfg


def data_dir(cfg: dict) -> Path:
    return ROOT / cfg["paths"]["data"]


def data_source(cfg: dict) -> str:
    """The data-source tag carried by every output: sample mode is always synthetic."""
    return "synthetic" if cfg["mode"] == "sample" else "real"


def config_hash(cfg: dict) -> str:
    clean = {k: v for k, v in cfg.items() if k != "ee_project"}
    return hashlib.sha256(json.dumps(clean, sort_keys=True, default=str).encode()).hexdigest()[:12]
