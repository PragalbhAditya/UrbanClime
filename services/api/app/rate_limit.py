from collections.abc import Iterator
from contextlib import contextmanager, suppress

from fastapi import HTTPException
from redis import Redis
from redis.exceptions import LockError

from app.config import settings

redis = Redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2)


def limit(key: str, times: int, seconds: int) -> None:
    """Allow `times` calls per window. If Redis is down, requests fail (503) instead of going unlimited."""
    # ponytail: fixed window, so a burst across the boundary can reach twice the limit.
    bucket = f"limit:{key}"
    pipe = redis.pipeline()
    pipe.incr(bucket)
    pipe.expire(bucket, seconds, nx=True)
    pipe.ttl(bucket)
    count, _, remaining = pipe.execute()
    if count > times:
        raise HTTPException(
            429,
            "Too many attempts. Wait a few minutes and try again.",
            {"Retry-After": str(max(remaining, 1))},
        )


@contextmanager
def one_at_a_time(key: str, seconds: int, message: str) -> Iterator[None]:
    """Refuse a second run while the first is going. `seconds` frees the way if this server stops midway."""
    lock = redis.lock(f"lock:{key}", timeout=seconds, blocking=False)
    if not lock.acquire():
        raise HTTPException(409, message)
    try:
        yield
    finally:
        with suppress(LockError):  # it ran out of time, so there is nothing left to release
            lock.release()
