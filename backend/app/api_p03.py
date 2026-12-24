"""P03 API: learning-circle sessions and their agenda (all under /api/v1). Follow-ups, recaps, briefs follow.

Routes
  GET  /sessions?circle_id&cursor&limit     sessions of one circle, newest start first
  POST /sessions                            plan a session (next cadence occurrence, or an explicit local time)
  POST /sessions/{id}/transitions           open, close, publish or cancel (with a reason)
  GET  /sessions/{id}/agenda                the one agenda queue (plus eligible updates for facilitators)
  POST /sessions/{id}/agenda                add a P02 update (pinned revision) or a live topic
  PUT  /sessions/{id}/agenda-order          reorder what the caller can see (e.g. an early speaker first)
  PATCH /sessions/{id}/agenda/{item}        status, discussion note, timebox, early flag (additive route)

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


# ---- agenda (P03-B3) -----------------------------------------------------------------
#
# One queue per session for every origin: 'async' (a P02 update pinned to the exact revision that was
# current when it was added), 'live' (a topic raised by a facilitator) and 'carried' (an existing
# follow-up, P03-B4). Readership is applied on every request, before anything is returned or counted:
#   - live and carried items: every circle participant;
#   - async items: the caller can read the PINNED revision now - it was shared (submitted) with the
#     circle, the update is not withdrawn, its current revision is not private (an explicit later
#     restriction hides it, as in P02), and for project context the caller holds a current grant.
#     The author always sees their own item.
# Hidden items leave no gap: callers see positions 1..n of what they may see, never the stored position.

AGENDA_LIMIT = 100
EDITABLE = {"planned", "open"}
NOTES_OPEN = {"planned", "open", "closed"}
ITEM_STATUS = Literal["queued", "discussing", "discussed", "parked"]


class AgendaAdd(Strict):
    source_checkin_id: Optional[uuid.UUID] = None
    topic: Optional[str] = Field(default=None, max_length=280)
    timebox_minutes: Optional[int] = Field(default=None, ge=1, le=240)
    early: bool = False

    @field_validator("topic")
    @classmethod
    def topic_text(cls, value):
        value = (value or "").strip()
        return value or None


class AgendaOrder(Strict):
    expected_version: int = Field(gt=0)
    item_ids: list[uuid.UUID] = Field(min_length=1, max_length=AGENDA_LIMIT)


class AgendaItemUpdate(Strict):
    expected_version: int = Field(gt=0)
    status: Optional[ITEM_STATUS] = None
    decision: Optional[str] = Field(default=None, max_length=4000)
    timebox_minutes: Optional[int] = Field(default=None, ge=1, le=240)
    early: Optional[bool] = None


AGENDA_SQL = """
    SELECT a.*, k.author_principal_id, k.status AS checkin_status, k.project_ref_id, k.window_key,
           k.latest_revision_id, author.display_name AS author_name,
           r.revision_number AS pinned_number, r.summary, r.detail, r.intent, r.visibility AS pinned_visibility,
           r.submitted_at AS pinned_submitted_at, lr.visibility AS current_visibility,
           pr.external_key, pr.title AS project_title,
           f.title AS followup_title, f.state AS followup_state, f.due_on AS followup_due,
           fo.display_name AS followup_owner
    FROM agenda_item a
    LEFT JOIN checkin k ON k.org_id = a.org_id AND k.id = a.source_checkin_id
    LEFT JOIN principal author ON author.id = k.author_principal_id
    LEFT JOIN checkin_revision r ON r.org_id = a.org_id AND r.id = a.source_revision_id
    LEFT JOIN checkin_revision lr ON lr.org_id = k.org_id AND lr.id = k.latest_revision_id
    LEFT JOIN project_ref pr ON pr.org_id = k.org_id AND pr.id = k.project_ref_id
    LEFT JOIN followup_item f ON f.org_id = a.org_id AND f.id = a.carried_followup_id
    LEFT JOIN principal fo ON fo.id = f.owner_principal_id
    WHERE a.org_id = :o AND a.session_id = :s
"""


def _item_visible(row, me, projects) -> bool:
    if row.origin != "async":
        return True
    if row.author_principal_id == me:
        return True
    return (row.checkin_status in ("submitted", "corrected") and row.pinned_visibility == "circle"
            and row.pinned_submitted_at is not None and row.current_visibility == "circle"
            and (row.project_ref_id is None or row.project_ref_id in projects))


def visible_agenda(connection, session, session_id):
    """Rows the caller may see, in stored order (positions are never exposed)."""
    projects = scope.visible_project_ids(connection, session.org_id, session.principal_id)
    rows = connection.execute(text(AGENDA_SQL + " ORDER BY a.position"),
                              {"o": session.org_id, "s": session_id}).all()
    return [r for r in rows if _item_visible(r, session.principal_id, projects)]


def _links(connection, org_id, revision_ids):
    if not revision_ids:
        return {}
    found = {}
    for e in connection.execute(text(
            "SELECT revision_id, opaque_reference, classification FROM scoped_evidence_ref "
            "WHERE org_id = :o AND revision_id = ANY(:r) ORDER BY created_at, id"),
            {"o": org_id, "r": list(revision_ids)}):
        found.setdefault(e.revision_id, []).append({"url": e.opaque_reference, "classification": e.classification})
    return found


def item_view(row, number, me, links):
    view = {"id": str(row.id), "number": number, "origin": row.origin, "status": row.status, "early": row.early,
            "timebox_minutes": row.timebox_minutes, "decision": row.decision, "version": row.version,
            "topic": row.topic}
    if row.origin == "async":
        withdrawn = row.checkin_status == "withdrawn"
        view["source"] = {
            "checkin_id": str(row.source_checkin_id), "window_key": _iso(row.window_key),
            "author": {"display_name": row.author_name, "is_you": row.author_principal_id == me},
            "project": ({"id": str(row.project_ref_id), "external_key": row.external_key, "title": row.project_title}
                        if row.project_ref_id else None),
            "pinned": {"summary": row.summary, "detail": row.detail, "intent": row.intent,
                       "submitted_at": _iso(row.pinned_submitted_at),
                       "evidence_links": links.get(row.source_revision_id, [])},
            "newer_version_available": (not withdrawn and row.latest_revision_id != row.source_revision_id
                                        and row.current_visibility == "circle"),
            "withdrawn": withdrawn,      # only ever true for the author's own item
        }
        if row.author_principal_id == me:
            view["source"]["pinned"]["revision"] = row.pinned_number
    elif row.origin == "carried":
        view["followup"] = {"id": str(row.carried_followup_id), "title": row.followup_title,
                            "owner": row.followup_owner, "state": row.followup_state, "due_on": _iso(row.followup_due)}
    return view


def agenda_view(connection, session, srow):
    rows = visible_agenda(connection, session, srow.id)
    links = _links(connection, session.org_id,
                   [r.source_revision_id for r in rows if r.origin == "async" and r.project_ref_id])
    body = {"session": session_view(connection, session, srow),
            "items": [item_view(r, n, session.principal_id, links) for n, r in enumerate(rows, start=1)]}
    if is_facilitator(connection, session, srow.circle_id) and srow.state in EDITABLE:
        body["candidates"] = candidates_view(connection, session, srow)
    return body


def candidates_view(connection, session, srow):
    """Shared P02 updates of this circle from the 14 days before the session that the caller can read
    and that are not on the agenda yet. Private, draft and withdrawn updates never appear."""
    projects = list(scope.visible_project_ids(connection, session.org_id, session.principal_id))
    local_day = datetime.fromisoformat(occurrence.local_view(srow.starts_at, srow.timezone)["local_start"]).date()
    rows = connection.execute(text("""
        SELECT k.id, k.window_key, k.project_ref_id, pr.external_key, pr.title, author.display_name,
               k.author_principal_id, r.summary, r.intent, r.detail IS NOT NULL AS has_detail
        FROM checkin k
        JOIN checkin_revision r ON r.org_id = k.org_id AND r.id = k.latest_revision_id
        JOIN principal author ON author.id = k.author_principal_id
        LEFT JOIN project_ref pr ON pr.org_id = k.org_id AND pr.id = k.project_ref_id
        WHERE k.org_id = :o AND k.circle_id = :c AND k.status IN ('submitted','corrected')
          AND r.visibility = 'circle' AND k.window_key BETWEEN :from AND :to
          AND (k.project_ref_id IS NULL OR k.project_ref_id = ANY(CAST(:p AS uuid[])))
          AND NOT EXISTS (SELECT 1 FROM agenda_item a WHERE a.session_id = :s AND a.source_checkin_id = k.id)
        ORDER BY k.updated_at DESC, k.id DESC LIMIT 50
    """), {"o": session.org_id, "c": srow.circle_id, "s": srow.id, "p": projects,
           "from": date.fromordinal(local_day.toordinal() - 14), "to": local_day}).all()
    return [{"checkin_id": str(r.id), "window_key": _iso(r.window_key), "summary": r.summary, "intent": r.intent,
             "has_detail": r.has_detail,
             "author": {"display_name": r.display_name, "is_you": r.author_principal_id == session.principal_id},
             "project": ({"id": str(r.project_ref_id), "external_key": r.external_key, "title": r.title}
                         if r.project_ref_id else None)} for r in rows]


def _agenda_replay(session, session_id):
    def rebuild(connection, stored):
        srow = connection.execute(text(SESSION_SQL + " AND s.id = :s"),
                                  {"o": session.org_id, "s": session_id}).first()
        return agenda_view(connection, session, srow)
    return rebuild


def _authorize_facilitator_on(request, session, raw_id, action):
    with engine.connect() as connection:
        row = load_session(connection, session, raw_id)
        require_facilitator(connection, request, session, row.circle_id, action)
        return row.id


def _locked_session(connection, request, session, session_id, action, states):
    srow = load_session(connection, session, session_id, lock=True)
    require_facilitator(connection, request, session, srow.circle_id, action)
    if srow.state not in states:
        raise ApiError(409, "SESSION_LOCKED", state=srow.state)
    return srow


@router.get("/sessions/{session_id}/agenda")
def get_agenda(session_id: str, session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        return agenda_view(connection, session, load_session(connection, session, session_id))


@router.post("/sessions/{session_id}/agenda", status_code=201)
def add_agenda_item(session_id: str, body: AgendaAdd, request: Request,
                    session: SessionContext = Depends(require_session)):
    if (body.source_checkin_id is None) == (body.topic is None):
        raise ApiError(422, "INVALID_REQUEST", fields=["source_checkin_id", "topic"])   # exactly one source
    sid = _authorize_facilitator_on(request, session, session_id, "agenda.add")

    def handler(connection):
        srow = _locked_session(connection, request, session, sid, "agenda.add", EDITABLE)
        count = connection.execute(text("SELECT count(*), coalesce(max(position), 0) FROM agenda_item "
                                        "WHERE org_id = :o AND session_id = :s"),
                                   {"o": session.org_id, "s": srow.id}).first()
        if count[0] >= AGENDA_LIMIT:
            raise ApiError(409, "AGENDA_FULL")
        source_revision = None
        if body.source_checkin_id is not None:
            projects = scope.visible_project_ids(connection, session.org_id, session.principal_id)
            k = connection.execute(text("""
                SELECT k.id, k.circle_id, k.status, k.project_ref_id, k.author_principal_id, k.latest_revision_id,
                       r.visibility, r.submitted_at
                FROM checkin k JOIN checkin_revision r ON r.org_id = k.org_id AND r.id = k.latest_revision_id
                WHERE k.org_id = :o AND k.id = :k
            """), {"o": session.org_id, "k": body.source_checkin_id}).first()
            eligible = (k is not None and k.circle_id == srow.circle_id and k.status in ("submitted", "corrected")
                        and k.visibility == "circle" and k.submitted_at is not None
                        and (k.project_ref_id is None or k.project_ref_id in projects))
            if not eligible:
                raise ApiError(404, "NOT_FOUND")          # same as missing: nothing about hidden updates
            if connection.execute(text("SELECT 1 FROM agenda_item WHERE session_id = :s AND source_checkin_id = :k"),
                                  {"s": srow.id, "k": k.id}).first():
                raise ApiError(409, "ALREADY_ON_AGENDA")
            source_revision = k.latest_revision_id
        item_id = connection.execute(text("""
            INSERT INTO agenda_item(org_id, session_id, position, origin, source_checkin_id, source_revision_id,
                                    topic, early, timebox_minutes, added_by)
            VALUES (:o, :s, :p, :origin, :k, :r, :t, :e, :tb, :b) RETURNING id
        """), {"o": session.org_id, "s": srow.id, "p": count[1] + 1,
               "origin": "async" if source_revision else "live", "k": body.source_checkin_id, "r": source_revision,
               "t": body.topic, "e": body.early, "tb": body.timebox_minutes, "b": session.principal_id}).scalar_one()
        connection.execute(text("UPDATE session SET version = version + 1 WHERE id = :s"), {"s": srow.id})
        audit(connection, request, session, "agenda.add", "agenda_item", item_id, 1,
              details={"origin": "async" if source_revision else "live"})
        srow = connection.execute(text(SESSION_SQL + " AND s.id = :s"), {"o": session.org_id, "s": srow.id}).first()
        return 201, agenda_view(connection, session, srow)

    return run_command(request, session, body.model_dump(mode="json"), handler,
                       replay=_agenda_replay(session, sid))


@router.put("/sessions/{session_id}/agenda-order")
def reorder_agenda(session_id: str, body: AgendaOrder, request: Request,
                   session: SessionContext = Depends(require_session)):
    sid = _authorize_facilitator_on(request, session, session_id, "agenda.reorder")

    def handler(connection):
        srow = _locked_session(connection, request, session, sid, "agenda.reorder", EDITABLE)
        check_version(body.expected_version, srow.version)
        rows = visible_agenda(connection, session, srow.id)
        if len(set(body.item_ids)) != len(body.item_ids) or {r.id for r in rows} != set(body.item_ids):
            raise ApiError(422, "INVALID_REQUEST", fields=["item_ids"])   # must list exactly what you can see
        slots = sorted(r.position for r in rows)        # hidden items keep their own slots
        for slot, item_id in zip(slots, body.item_ids):
            connection.execute(text("UPDATE agenda_item SET position = :p, updated_at = now() WHERE id = :i"),
                               {"p": slot, "i": item_id})
        version = connection.execute(text("UPDATE session SET version = version + 1 WHERE id = :s RETURNING version"),
                                     {"s": srow.id}).scalar_one()
        audit(connection, request, session, "agenda.reorder", "session", srow.id, version,
              details={"items": len(body.item_ids)})
        srow = connection.execute(text(SESSION_SQL + " AND s.id = :s"), {"o": session.org_id, "s": srow.id}).first()
        return 200, agenda_view(connection, session, srow)

    return run_command(request, session, body.model_dump(mode="json"), handler,
                       replay=_agenda_replay(session, sid))


@router.patch("/sessions/{session_id}/agenda/{item_id}")
def update_agenda_item(session_id: str, item_id: str, body: AgendaItemUpdate, request: Request,
                       session: SessionContext = Depends(require_session)):
    sid = _authorize_facilitator_on(request, session, session_id, "agenda.update")
    iid = scope.parse_id(item_id)
    changes = body.model_dump(exclude_unset=True, exclude={"expected_version"})
    if not changes:
        raise ApiError(422, "INVALID_REQUEST", fields=["status", "decision", "timebox_minutes", "early"])
    if "decision" in changes:
        changes["decision"] = (changes["decision"] or "").strip() or None

    def handler(connection):
        srow = _locked_session(connection, request, session, sid, "agenda.update", NOTES_OPEN)
        row = next((r for r in visible_agenda(connection, session, srow.id) if r.id == iid), None)
        if row is None:
            raise ApiError(404, "NOT_FOUND")
        check_version(body.expected_version, row.version)
        sets = ", ".join(f"{name} = :{name}" for name in changes)
        connection.execute(text(f"UPDATE agenda_item SET {sets}, version = version + 1, updated_at = now() "
                                "WHERE id = :i"), changes | {"i": iid})
        audit(connection, request, session, "agenda.update", "agenda_item", iid, row.version + 1,
              details={"fields": sorted(changes), **({"status": changes["status"]} if "status" in changes else {})})
        srow = connection.execute(text(SESSION_SQL + " AND s.id = :s"), {"o": session.org_id, "s": srow.id}).first()
        return 200, agenda_view(connection, session, srow)

    return run_command(request, session, body.model_dump(mode="json") | {"item": str(iid)}, handler,
                       replay=_agenda_replay(session, sid))
