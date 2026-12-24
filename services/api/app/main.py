import logging
import time
import uuid

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy.exc import IntegrityError
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from app.config import settings
from app.routes import (
    admin,
    auth,
    dashboard,
    designs,
    files,
    health,
    organizations,
    projects,
    simulations,
    sites,
    weather,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx2").setLevel(logging.WARNING)  # it logs what people search for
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


def _refusal(request: Request) -> JSONResponse | None:
    if request.method not in SAFE_METHODS and request.headers.get("origin") != settings.web_origin:
        return JSONResponse({"detail": "This request didn't come from UrbanClime."}, 403)
    length = request.headers.get("content-length", "0")
    if not length.isdigit() or int(length) > settings.max_upload_bytes + FORM_OVERHEAD:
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
    projects,
    files,
    sites,
    designs,
    weather,
    simulations,
    dashboard,
    admin,
):
    api.include_router(module.router)
app.include_router(api)
