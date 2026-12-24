"""P03 API: learning-circle sessions (all under /api/v1). Agenda, follow-ups, recaps and briefs follow.

Routes
  GET  /sessions?circle_id&cursor&limit     sessions of one circle, newest start first
  POST /sessions                            plan a session (next cadence occurrence, or an explicit local time)
  POST /sessions/{id}/transitions           open, close, publish or cancel (with a reason)

Access
- Facilitators of the circle (several may exist, CQ-P01-001) plan and move sessions.
- Members, facilitators and mentors of the circle read them. Organization administration alone is not
  participation: an org admin without a circle role gets 403 (audited), as for the P02 pulse.
- Every command authorizes BEFORE the idempotency lookup, and replays are rebuilt from current state, so a
  retry after access is removed is answered like a fresh request (P02 GAP-014).
- Nothing about attendance is recorded or derived.
"""
import base64
import json
import uuid
from datetime import date, datetime, timezone
from typing import Literal, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from app import occurrence, scope
from app.commands import audit, audit_denied, check_version, run_command
from app.db import engine
from app.errors import ApiError
from app.identity import SessionContext, require_session

router = APIRouter(prefix="/api/v1", tags=["p03"])

Mode = Literal["live", "hybrid", "async"]
# Allowed moves. Publishing needs a recap (P03-B4); cancelling needs a reason.
TRANSITIONS = {"open": ({"planned"}, "open"), "close": ({"open"}, "closed"),
               "publish": ({"closed"}, "published"), "cancel": ({"planned", "open"}, "cancelled")}
STAMP = {"open": "opened_at", "closed": "closed_at", "published": "published_at", "cancelled": "cancelled_at"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SessionCreate(Strict):
    circle_id: uuid.UUID
    mode: Mode = "hybrid"
    local_start: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}T([01]\d|2[0-3]):[0-5]\d$")
    duration_minutes: int = Field(default=60, ge=5, le=480)

    @field_validator("local_start")
    @classmethod
    def real_date(cls, value):
        if value is not None:
            datetime.fromisoformat(value)        # month 13, 30 February... -> 422 local_start
        return value


class Transition(Strict):
    action: Literal["open", "close", "publish", "cancel"]
    expected_version: int = Field(gt=0)
    reason: Optional[str] = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def reason_text(cls, value):
        value = (value or "").strip()
        return value or None


# ---- helpers ---------------------------------------------------------------------

def _encode_cursor(moment: datetime, row_id) -> str:
    return base64.urlsafe_b64encode(json.dumps([moment.isoformat(), str(row_id)]).encode()).decode().rstrip("=")


def _decode_cursor(cursor):
    if not cursor:
        return None, None
    try:
        moment, row_id = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        return datetime.fromisoformat(moment), uuid.UUID(row_id)
    except (ValueError, TypeError):
        raise ApiError(422, "INVALID_REQUEST", fields=["cursor"]) from None


def _iso(value):
    return value.isoformat() if isinstance(value, (datetime, date)) else value


def is_facilitator(connection, session, circle_id) -> bool:
    return scope.has_role(connection, session.org_id, session.principal_id, "facilitator", circle_id)


def require_participant(connection, request, session, circle_id, action):
    """Circle members, facilitators and mentors; 404 when the circle is not visible, 403 (audited) otherwise."""
    if scope.circle_participation(connection, session.org_id, session.principal_id, circle_id) is None:
        if scope.circle_access(connection, session.org_id, session.principal_id, circle_id) is None:
            raise ApiError(404, "NOT_FOUND")
        audit_denied(request, session, action)
        raise ApiError(403, "FORBIDDEN")


def require_facilitator(connection, request, session, circle_id, action):
    require_participant(connection, request, session, circle_id, action)
    if not is_facilitator(connection, session, circle_id):
        audit_denied(request, session, action)
        raise ApiError(403, "FORBIDDEN")


SESSION_SQL = """
    SELECT s.*, c.name AS circle_name FROM session s
    JOIN circle c ON c.org_id = s.org_id AND c.id = s.circle_id
    WHERE s.org_id = :o
"""


def load_session(connection, session, raw_id, lock=False):
    """The session row if the caller participates in its circle; 404 otherwise (identical to missing)."""
    session_id = scope.parse_id(raw_id)
    if lock:
        connection.execute(text("SELECT 1 FROM session WHERE org_id = :o AND id = :s FOR UPDATE"),
                           {"o": session.org_id, "s": session_id})
    row = connection.execute(text(SESSION_SQL + " AND s.id = :s"), {"o": session.org_id, "s": session_id}).first()
    if row is None or scope.circle_participation(connection, session.org_id, session.principal_id,
                                                 row.circle_id) is None:
        raise ApiError(404, "NOT_FOUND")
    return row


def session_view(connection, session, row) -> dict:
    return {
        "id": str(row.id),
        "circle": {"id": str(row.circle_id), "name": row.circle_name},
        "mode": row.mode, "state": row.state, "version": row.version,
        "starts_at": _iso(row.starts_at.astimezone(timezone.utc)), "timezone": row.timezone,
        **occurrence.local_view(row.starts_at, row.timezone),
        "duration_minutes": row.duration_minutes, "cadence_version": row.cadence_version,
        "cancel_reason": row.cancel_reason,
        "opened_at": _iso(row.opened_at), "closed_at": _iso(row.closed_at),
        "published_at": _iso(row.published_at), "cancelled_at": _iso(row.cancelled_at),
        "can_facilitate": is_facilitator(connection, session, row.circle_id),
    }


def _reload(connection, session, session_id):
    row = connection.execute(text(SESSION_SQL + " AND s.id = :s"), {"o": session.org_id, "s": session_id}).first()
    return session_view(connection, session, row)


def _replay(session):
    def rebuild(connection, stored):
        return _reload(connection, session, uuid.UUID(stored["id"]))
    return rebuild


# ---- routes ----------------------------------------------------------------------

@router.get("/sessions")
def list_sessions(request: Request, circle_id: str, session: SessionContext = Depends(require_session),
                  cursor: Optional[str] = None, limit: int = Query(20, ge=1, le=100)):
    after_moment, after_id = _decode_cursor(cursor)
    circle = scope.parse_id(circle_id)
    with engine.connect() as connection:
        require_participant(connection, request, session, circle, "session.read")
        rows = connection.execute(text(SESSION_SQL + """
              AND s.circle_id = :c
              AND (CAST(:m AS timestamptz) IS NULL
                   OR (s.starts_at, s.id) < (CAST(:m AS timestamptz), CAST(:i AS uuid)))
            ORDER BY s.starts_at DESC, s.id DESC LIMIT :limit
        """), {"o": session.org_id, "c": circle, "m": after_moment, "i": after_id, "limit": limit + 1}).all()
        items = [session_view(connection, session, r) for r in rows[:limit]]
        can_plan = is_facilitator(connection, session, circle)
    next_cursor = _encode_cursor(rows[limit - 1].starts_at, rows[limit - 1].id) if len(rows) > limit else None
    return {"items": items, "next_cursor": next_cursor, "can_plan": can_plan}


@router.post("/sessions", status_code=201)
def create_session(body: SessionCreate, request: Request, session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        require_facilitator(connection, request, session, body.circle_id, "session.create")

    def handler(connection):
        require_facilitator(connection, request, session, body.circle_id, "session.create")
        circle = connection.execute(text(
            "SELECT timezone, cadence, cadence_version FROM circle WHERE org_id = :o AND id = :c FOR UPDATE"),
            {"o": session.org_id, "c": body.circle_id}).first()
        try:
            zone = ZoneInfo(circle.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ApiError(409, "CIRCLE_TIMEZONE_UNSUPPORTED") from None
        live = connection.execute(text(
            "SELECT starts_at FROM session WHERE org_id = :o AND circle_id = :c AND state <> 'cancelled'"),
            {"o": session.org_id, "c": body.circle_id}).scalars().all()
        now = datetime.now(timezone.utc)
        if body.local_start:
            local = datetime.fromisoformat(body.local_start)
            if not occurrence.exists(local.date(), local.time(), zone):
                raise ApiError(422, "INVALID_REQUEST", fields=["local_start"])   # inside a DST gap
            starts_at = occurrence.to_utc(local.date(), local.time(), zone)
            if starts_at <= now:
                raise ApiError(422, "INVALID_REQUEST", fields=["local_start"])
            existing = connection.execute(text(
                "SELECT id FROM session WHERE org_id = :o AND circle_id = :c AND starts_at = :t "
                "AND state <> 'cancelled'"), {"o": session.org_id, "c": body.circle_id, "t": starts_at}).scalar()
            if existing:
                raise ApiError(409, "SESSION_EXISTS", session_id=str(existing))
        else:
            anchor = max(live).astimezone(zone).date() if live else None
            found = occurrence.candidates(circle.cadence or {}, circle.timezone, now, anchor, taken=set(live))
            if not found:
                raise ApiError(409, "NO_CANDIDATE_TIME")
            starts_at = found[0]
        session_id = connection.execute(text("""
            INSERT INTO session(org_id, circle_id, mode, starts_at, timezone, cadence_version, duration_minutes,
                                created_by)
            VALUES (:o, :c, :m, :t, :z, :cv, :d, :b) RETURNING id
        """), {"o": session.org_id, "c": body.circle_id, "m": body.mode, "t": starts_at, "z": circle.timezone,
               "cv": circle.cadence_version, "d": body.duration_minutes, "b": session.principal_id}).scalar_one()
        audit(connection, request, session, "session.create", "session", session_id, 1,
              details={"mode": body.mode})
        return 201, _reload(connection, session, session_id)

    return run_command(request, session, body.model_dump(mode="json"), handler, replay=_replay(session))


@router.post("/sessions/{session_id}/transitions")
def transition_session(session_id: str, body: Transition, request: Request,
                       session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        row = load_session(connection, session, session_id)
        require_facilitator(connection, request, session, row.circle_id, "session.transition")
    if body.action == "cancel" and not body.reason:
        raise ApiError(422, "INVALID_REQUEST", fields=["reason"])
    if body.action != "cancel" and body.reason:
        raise ApiError(422, "INVALID_REQUEST", fields=["reason"])

    def handler(connection):
        current = load_session(connection, session, session_id, lock=True)
        require_facilitator(connection, request, session, current.circle_id, "session.transition")
        check_version(body.expected_version, current.version)
        allowed_from, target = TRANSITIONS[body.action]
        if current.state not in allowed_from:
            raise ApiError(409, "INVALID_TRANSITION", state=current.state)
        if body.action == "publish" and not connection.execute(text(
                "SELECT 1 FROM recap_revision WHERE org_id = :o AND session_id = :s"),
                {"o": session.org_id, "s": current.id}).first():
            raise ApiError(409, "RECAP_REQUIRED")
        version = connection.execute(text(f"""
            UPDATE session SET state = :t, version = version + 1, {STAMP[target]} = now(),
                   cancel_reason = CASE WHEN :t = 'cancelled' THEN :r ELSE cancel_reason END
            WHERE id = :s RETURNING version
        """), {"t": target, "r": body.reason, "s": current.id}).scalar_one()
        audit(connection, request, session, "session.transition", "session", current.id, version,
              details={"from": current.state, "to": target})
        return 200, _reload(connection, session, current.id)

    return run_command(request, session, body.model_dump(mode="json"), handler, replay=_replay(session))
