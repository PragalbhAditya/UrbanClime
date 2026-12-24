import logging
from collections.abc import Callable

from fastapi import APIRouter, Response
from sqlalchemy import text

from app import storage
from app.db import engine
from app.rate_limit import redis

router = APIRouter(prefix="/health", tags=["health"])
log = logging.getLogger("urbanclime.health")


def _database() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def _works(name: str, check: Callable[[], object]) -> bool:
    try:
        check()
    except Exception:
        log.exception("%s is unavailable", name)
        return False
    return True


@router.get("")
def alive() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(response: Response) -> dict[str, bool]:
    checks: dict[str, Callable[[], object]] = {
        "database": _database, "redis": redis.ping, "storage": storage.check,
    }  # fmt: skip
    results = {name: _works(name, check) for name, check in checks.items()}
    if not all(results.values()):
        response.status_code = 503
    return results
