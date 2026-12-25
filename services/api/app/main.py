import logging
import time
import uuid

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy.exc import IntegrityError
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from app import alerts
from app.config import settings
from app.routes import (
    auth,
    billing,
    comparison,
    dashboard,
    designs,
    devices,
    files,
    health,
    heat_maps,
    interventions,
    organizations,
    projects,
    reports,
    simulations,
    sites,
    suggestions,
    weather,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx2").setLevel(logging.WARNING)  # it logs what people search for
alerts.watch()
log = logging.getLogger("urbanclime.http")

development = settings.environment == "development"
app = FastAPI(
    title="UrbanClime API",
    version="0.1.0",
    docs_url="/api/docs" if development else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if development else None,
)

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
FORM_OVERHEAD = 1024 * 1024
READINGS = "/api/v1/readings"
MAX_READINGS = 256 * 1024


def _refusal(request: Request) -> JSONResponse | None:
    # Stations aren't browsers. They prove who they are with a key in a header, never with a cookie, so
    # another website can't make them send anything.
    station = request.url.path == READINGS
    if (
        not station
        and request.method not in SAFE_METHODS
        and request.headers.get("origin") != settings.web_origin
    ):
        return JSONResponse({"detail": "This request didn't come from UrbanClime."}, 403)
    length = request.headers.get("content-length", "0")
    most = MAX_READINGS if station else settings.max_upload_bytes + FORM_OVERHEAD
    if not length.isdigit() or int(length) > most:
        return JSONResponse({"detail": "This request is too large."}, 413)
    return None


@app.middleware("http")
async def guard(request: Request, call_next: RequestResponseEndpoint) -> Response:
    request_id, started = uuid.uuid4().hex, time.perf_counter()
    try:
        response = _refusal(request) or await call_next(request)
    except Exception:
        log.exception("request failed id=%s", request_id)
        response = JSONResponse({"detail": "Something went wrong on our side. Try again."}, 500)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers.setdefault("Cache-Control", "no-store")
    log.info(
        "%s %s status=%s ms=%.0f id=%s",
        request.method,
        request.url.path,
        response.status_code,
        (time.perf_counter() - started) * 1000,
        request_id,
    )
    return response


@app.exception_handler(RequestValidationError)
def invalid(request: Request, error: RequestValidationError) -> JSONResponse:
    """FastAPI's own answer repeats what was sent, and fails when that holds a number JSON can't write."""
    problems = [{key: e[key] for key in ("type", "loc", "msg")} for e in error.errors()]
    return JSONResponse({"detail": problems}, 422)


@app.exception_handler(IntegrityError)
def conflict(request: Request, error: IntegrityError) -> JSONResponse:
    log.warning("conflicting change path=%s", request.url.path)
    return JSONResponse({"detail": "Someone else just changed this. Reload and try again."}, 409)


@app.exception_handler(RedisError)
def unavailable(request: Request, error: RedisError) -> JSONResponse:
    log.error("redis is unavailable: %s", error)
    return JSONResponse({"detail": "UrbanClime is temporarily unavailable. Try again soon."}, 503)


api = APIRouter(prefix="/api/v1")
for module in (
    health,
    auth,
    organizations,
    billing,
    projects,
    reports,
    files,
    sites,
    designs,
    weather,
    heat_maps,
    simulations,
    comparison,
    suggestions,
    devices,
    interventions,
    dashboard,
):
    api.include_router(module.router)
app.include_router(api)
