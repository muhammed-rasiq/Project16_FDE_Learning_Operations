"""Write-command plumbing: idempotency, audit and optimistic versions.

A command runs in one transaction together with its audit rows and its
idempotency record, so either everything is stored or nothing is.

Idempotency-Key header (8-128 chars) is required on every write:
- same key, same request  -> the stored response is replayed (Idempotent-Replay: true), nothing re-executes;
- same key, different request -> 409 IDEMPOTENCY_KEY_REUSED;
- failed commands are not stored, so a corrected retry may reuse the key.
"""
import hashlib
import json

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import engine
from app.errors import ApiError
from app.identity import SessionContext, correlation_id

# Unique constraints that mean "this already exists" rather than a programming error.
CONFLICT_CONSTRAINTS = {
    "uq_membership_org_principal": "ALREADY_MEMBER",
    "uq_circle_org_key": "DUPLICATE_KEY",
    "uq_project_ref_org_source_key": "DUPLICATE_REFERENCE",
    "uq_circle_member_active": "ALREADY_IN_CIRCLE",
    "uq_role_grant_active": "GRANT_ALREADY_ACTIVE",
    "uq_project_grant_active": "GRANT_ALREADY_ACTIVE",
    # P02: concurrent creates in one window, and two edits from the same base revision.
    "uq_checkin_live_project": "CHECKIN_EXISTS",
    "uq_checkin_live_general": "CHECKIN_EXISTS",
    "uq_checkin_revision_previous": "REVISION_CONFLICT",
    "uq_checkin_revision_number": "REVISION_CONFLICT",
}


def _constraint(error: IntegrityError):
    diag = getattr(getattr(error, "orig", None), "diag", None)
    return getattr(diag, "constraint_name", None)


def request_hash(request: Request, payload) -> str:
    canonical = json.dumps({"method": request.method, "path": request.url.path, "body": payload},
                           sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def run_command(request: Request, session: SessionContext, payload, handler, replay=None) -> JSONResponse:
    """Run handler once per Idempotency-Key. Callers authorize BEFORE calling (as the P01 routes do), so a
    replay is only answered for a caller who may still perform the command. If ``replay`` is given, a
    replayed response body is rebuilt by ``replay(connection, stored_body)`` from current state and current
    access, so a replay never returns information the caller can no longer see."""
    key = request.headers.get("Idempotency-Key", "")
    if not 8 <= len(key) <= 128:
        raise ApiError(400, "IDEMPOTENCY_KEY_REQUIRED")
    digest = request_hash(request, payload)
    ids = {"o": session.org_id, "p": session.principal_id, "k": key}
    for _attempt in range(2):
        try:
            with engine.begin() as connection:
                stored = connection.execute(text(
                    "SELECT request_hash, response_status, response_body FROM idempotency_record "
                    "WHERE org_id = :o AND principal_id = :p AND idempotency_key = :k FOR UPDATE"), ids).first()
                if stored is not None:
                    if stored.request_hash != digest:
                        raise ApiError(409, "IDEMPOTENCY_KEY_REUSED")
                    body = stored.response_body if replay is None else replay(connection, stored.response_body)
                    return JSONResponse(json.loads(json.dumps(body, default=str)), status_code=stored.response_status,
                                        headers={"Idempotent-Replay": "true"})
                status, body = handler(connection)
                connection.execute(text(
                    "INSERT INTO idempotency_record(org_id, principal_id, idempotency_key, request_hash, "
                    "response_status, response_body) VALUES (:o, :p, :k, :h, :s, CAST(:b AS jsonb))"),
                    {**ids, "h": digest, "s": status, "b": json.dumps(body, default=str)})
                return JSONResponse(json.loads(json.dumps(body, default=str)), status_code=status)
        except IntegrityError as error:
            name = _constraint(error)
            if name == "pk_idempotency_record":
                continue  # a concurrent identical request won; replay its stored result
            if name in CONFLICT_CONSTRAINTS:
                raise ApiError(409, CONFLICT_CONSTRAINTS[name]) from None
            if name and name.startswith("fk_"):
                raise ApiError(404, "NOT_FOUND") from None  # wrong-organization reference
            raise
    raise ApiError(409, "CONCURRENT_REQUEST")


def audit(connection, request: Request, session: SessionContext, action: str, target_type: str,
          target_id=None, target_version=None, result="success", details=None) -> None:
    connection.execute(text("""
        INSERT INTO audit_event(org_id, actor_principal_id, action, target_type, target_id, target_version,
                                result, correlation_id, details)
        VALUES (:o, :p, :a, :tt, :ti, :tv, :r, :cid, CAST(:d AS jsonb))
    """), {"o": session.org_id, "p": session.principal_id, "a": action, "tt": target_type, "ti": target_id,
           "tv": target_version, "r": result, "cid": correlation_id(request),
           "d": json.dumps(details or {}, default=str)})


def audit_denied(request: Request, session: SessionContext, action: str) -> None:
    """Record a refused attempt in its own transaction (the refused command itself rolls back)."""
    with engine.begin() as connection:
        audit(connection, request, session, action, "request", result="denied")


def check_version(expected: int, current: int) -> None:
    if expected != current:
        raise ApiError(409, "VERSION_CONFLICT", current_version=current)
