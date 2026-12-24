from contextlib import asynccontextmanager
import logging
import time
from collections import deque
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routes import api_router
from app.core.config import settings
from app.db.base import engine
from app.ingestion.storage import storage_healthcheck


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    engine.dispose()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
logger = logging.getLogger("resumeai.http")
logging.getLogger("resumeai").setLevel(settings.log_level.upper())
_rate_windows: dict[str, deque[float]] = {}
allowed_frontend_origins = {settings.frontend_url.rstrip("/")}
if settings.allowed_frontend_origins:
    allowed_frontend_origins.update(
        origin.strip().rstrip("/")
        for origin in settings.allowed_frontend_origins.split(",")
        if origin.strip()
    )
if settings.app_env == "development":
    allowed_frontend_origins.update(
        {"http://localhost:3000", "http://127.0.0.1:3000"}
    )
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(allowed_frontend_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Model-Admin-Token"],
)


@app.middleware("http")
async def security_and_request_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID")
    if not request_id or len(request_id) > 128 or any(ord(c) < 32 for c in request_id):
        request_id = uuid4().hex
    if request.method != "OPTIONS":
        now = time.monotonic()
        peer = request.client.host if request.client else "unknown"
        if peer not in _rate_windows and len(_rate_windows) >= 2048:
            _rate_windows.pop(next(iter(_rate_windows)))
        window = _rate_windows.setdefault(peer, deque())
        while window and window[0] <= now - 60:
            window.popleft()
        if len(window) >= settings.rate_limit_per_minute:
            logger.warning("request_rate_limited request_id=%s", request_id)
            response = JSONResponse(
                status_code=429,
                content={
                    "detail": {
                        "code": "RATE_LIMITED",
                        "message": "Too many requests. Try again shortly.",
                    }
                },
                headers={"Retry-After": "60", "X-Request-ID": request_id},
            )
            return _secure_headers(response)
        window.append(now)
        if len(_rate_windows) > 2048:
            for address, times in list(_rate_windows.items()):
                if not times or times[-1] <= now - 60:
                    _rate_windows.pop(address, None)
    declared_length = request.headers.get("content-length")
    if declared_length:
        try:
            if int(declared_length) > settings.max_request_body_bytes:
                response = JSONResponse(
                    status_code=413,
                    content={
                        "detail": {
                            "code": "REQUEST_TOO_LARGE",
                            "message": "Request body exceeds the configured limit.",
                        }
                    },
                )
                response.headers["X-Request-ID"] = request_id
                return _secure_headers(response)
        except ValueError:
            response = JSONResponse(
                status_code=400,
                content={
                    "detail": {
                        "code": "INVALID_CONTENT_LENGTH",
                        "message": "Invalid request length.",
                    }
                },
            )
            response.headers["X-Request-ID"] = request_id
            return _secure_headers(response)
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        logger.error(
            "request_failed request_id=%s method=%s path=%s error_category=%s",
            request_id,
            request.method,
            request.url.path,
            type(exc).__name__,
        )
        response = JSONResponse(
            status_code=500,
            content={
                "detail": {
                    "code": "INTERNAL_ERROR",
                    "message": "The request could not be completed.",
                }
            },
        )
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith(settings.api_v1_prefix) or request.url.path in {
        "/health",
        "/ready",
    }:
        response.headers["Cache-Control"] = "no-store"
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
    logger.info(
        "request_complete request_id=%s method=%s path=%s status=%s duration_ms=%d",
        request_id,
        request.method,
        request.url.path,
        response.status_code,
        int((time.perf_counter() - started) * 1000),
    )
    return response


def _secure_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
    return response


@app.get("/health", tags=["health"])
def liveness():
    return {"status": "ok"}


@app.get("/ready", tags=["health"])
def readiness():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        storage_ready = storage_healthcheck()
    except Exception:
        logger.error("readiness_failed error_category=infrastructure_unavailable")
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "database": "unknown",
                "storage": "unknown",
            },
        )
    if not storage_ready:
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "database": "ok", "storage": "unavailable"},
        )
    return {"status": "ready", "database": "ok", "storage": "ok"}


app.include_router(api_router, prefix=settings.api_v1_prefix)
