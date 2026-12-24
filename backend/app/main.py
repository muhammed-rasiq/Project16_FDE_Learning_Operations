import json
import logging
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import api_p01, api_p02, api_p03, identity
from app.db import engine, settings
from app.errors import ApiError, api_error_handler, validation_error_handler
from app.schema import expected_revision

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("operations")
app = FastAPI(title="FDE Learning Operations P00", version="0.1.0")
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.include_router(identity.router)
app.include_router(api_p01.router)
app.include_router(api_p02.router)
app.include_router(api_p03.router)


@app.middleware("http")
async def correlation(request, call_next):
    request.state.correlation_id = uuid4()
    identifier = str(request.state.correlation_id)
    started = perf_counter()
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = identifier
    response.headers["Cache-Control"] = "no-store"
    route = request.scope.get("route")
    log.info(json.dumps({"event": "http_request", "correlation_id": identifier,
                         "route": getattr(route, "path", "unmatched"),
                         "status": response.status_code,
                         "elapsed_ms": round((perf_counter() - started) * 1000)}))
    return response


@app.get("/health/live")
def live():
    return {"status": "alive"}


@app.get("/health/ready")
def ready():
    try:
        with engine.connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
        if revision == expected_revision():
            return {"status": "ready", "schema_revision": revision}
    except SQLAlchemyError:
        pass
    return JSONResponse({"status": "unavailable", "code": "SCHEMA_OR_DATABASE_UNAVAILABLE"}, status_code=503)


@app.get("/api/v1/foundation/summary")
def summary():
    try:
        with engine.connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
            if revision != expected_revision():
                return JSONResponse({"error": {"code": "SCHEMA_UNAVAILABLE"}}, status_code=503)
            samples = connection.execute(text(
                "SELECT id,label FROM foundation_sample ORDER BY id"
            )).mappings().all()
            worker = connection.execute(text(
                "SELECT last_seen_at, now()-last_seen_at < interval '30 seconds' AS recent "
                "FROM worker_heartbeat WHERE worker_id='main'"
            )).mappings().one_or_none()
            probe = connection.execute(text(
                "SELECT state,completed_at FROM probe_job WHERE id='initial-probe'"
            )).mappings().one_or_none()
            return {
                "mode": settings.mode,
                "schema_revision": revision,
                "samples": [dict(row) for row in samples],
                "worker": {
                    "state": "waiting" if worker is None else ("active" if worker["recent"] else "stale"),
                    "last_seen_at": worker["last_seen_at"].isoformat() if worker else None,
                },
                "probe": {
                    "state": probe["state"] if probe else "unseeded",
                    "completed_at": probe["completed_at"].isoformat() if probe and probe["completed_at"] else None,
                },
            }
    except SQLAlchemyError:
        return JSONResponse({"error": {"code": "DATABASE_OR_SCHEMA_UNAVAILABLE"}}, status_code=503)
