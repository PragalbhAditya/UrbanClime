"""Structured key=value logs: one line per pipeline stage with its timing and run_id."""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager

logging.basicConfig(level=logging.INFO, format="%(asctime)s level=%(levelname)s %(message)s")
log = logging.getLogger("urbanclime")


def kv(**fields) -> str:
    return " ".join(f"{k}={v}" for k, v in fields.items())


@contextmanager
def stage(name: str, **fields):
    t0 = time.perf_counter()
    log.info(kv(stage=name, status="start", **fields))
    try:
        yield
    finally:
        log.info(kv(stage=name, status="done", seconds=round(time.perf_counter() - t0, 2), **fields))
