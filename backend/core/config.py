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


def config_for(mode: str | None = None) -> dict:
    """A copy of the config with the mode forced (CLI --mode)."""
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
