"""Uniform API errors. Bodies carry a stable code, never details of records the caller cannot see."""
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(self, status: int, code: str, **extra):
        super().__init__(code)
        self.status = status
        self.code = code
        self.extra = extra


async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse({"error": {"code": exc.code, **exc.extra}}, status_code=exc.status)


async def validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    # Report which fields failed, without echoing submitted values back.
    fields = sorted({".".join(str(part) for part in error.get("loc", ())[1:]) or "body" for error in exc.errors()})
    return JSONResponse({"error": {"code": "INVALID_REQUEST", "fields": fields}}, status_code=422)
