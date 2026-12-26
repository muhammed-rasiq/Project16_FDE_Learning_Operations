"""P03 API: learning-circle sessions and their agenda (all under /api/v1). Follow-ups, recaps, briefs follow.

Routes
  GET  /sessions?circle_id&cursor&limit     sessions of one circle, newest start first
  POST /sessions                            plan a session (next cadence occurrence, or an explicit local time)
  POST /sessions/{id}/transitions           open, close, publish or cancel (with a reason)
  GET  /sessions/{id}/agenda                the one agenda queue (plus eligible updates for facilitators)
  POST /sessions/{id}/agenda                add a P02 update (pinned revision) or a live topic
  PUT  /sessions/{id}/agenda-order          reorder what the caller can see (e.g. an early speaker first)
  PATCH /sessions/{id}/agenda/{item}        status, discussion note, timebox, early flag (additive route)
  POST /sessions/{id}/follow-ups            owned follow-up, optionally committing the item's note in the same step
  PATCH /sessions/{id}/follow-ups/{f}       owner or facilitator marks done / dropped / open (additive route)
  POST /sessions/{id}/recaps                recap revision with frozen snapshot; corrections name their predecessor
  POST /sessions/{id}/addenda               late addition by a circle participant, kept apart from the recap
  GET  /sessions/{id}/brief                 catch-up brief (facilitators also get a preview before publishing)
  PATCH /circles/{id}/cadence               versioned cadence update (GAP-005, approved bounded addition)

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
    carried_followup_id: Optional[uuid.UUID] = None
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


def _item_visible(row, me, projects, carried_ok=None) -> bool:
    if row.origin == "carried":
        return carried_ok is None or row.carried_followup_id in carried_ok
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
    carried = {r.carried_followup_id for r in rows if r.origin == "carried"}
    carried_ok = {f for f in carried if followup_visible(connection, session, f)}
    return [r for r in rows if _item_visible(r, session.principal_id, projects, carried_ok)]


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
    facilitator = is_facilitator(connection, session, srow.circle_id)
    if facilitator and srow.state in EDITABLE:
        body["candidates"] = candidates_view(connection, session, srow)
        body["carry_candidates"] = carry_candidates(connection, session, srow)
    if facilitator and srow.state in NOTES_OPEN:
        body["owners"] = eligible_owners(connection, session.org_id, srow.circle_id)
    body["followups"] = [followup_view(f, session.principal_id)
                         for f in session_followups(connection, session, srow.id)]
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
    if sum(x is not None for x in (body.source_checkin_id, body.topic, body.carried_followup_id)) != 1:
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
        topic = body.topic
        if body.carried_followup_id is not None:
            f = connection.execute(text("""
                SELECT f.id, f.title, f.state, f.session_id, s.circle_id, s.starts_at
                FROM followup_item f JOIN session s ON s.org_id = f.org_id AND s.id = f.session_id
                WHERE f.org_id = :o AND f.id = :f
            """), {"o": session.org_id, "f": body.carried_followup_id}).first()
            if (f is None or f.circle_id != srow.circle_id or f.session_id == srow.id
                    or not followup_visible(connection, session, f.id)):
                raise ApiError(404, "NOT_FOUND")
            if f.state != "open":
                raise ApiError(409, "FOLLOWUP_NOT_OPEN")
            if connection.execute(text("SELECT 1 FROM agenda_item WHERE session_id = :s AND carried_followup_id = :f"),
                                  {"s": srow.id, "f": f.id}).first():
                raise ApiError(409, "ALREADY_ON_AGENDA")     # carrying never duplicates a commitment
            topic = f"Carried: {f.title}"[:280]
        origin = "async" if source_revision else ("carried" if body.carried_followup_id else "live")
        item_id = connection.execute(text("""
            INSERT INTO agenda_item(org_id, session_id, position, origin, source_checkin_id, source_revision_id,
                                    carried_followup_id, topic, early, timebox_minutes, added_by)
            VALUES (:o, :s, :p, :origin, :k, :r, :f, :t, :e, :tb, :b) RETURNING id
        """), {"o": session.org_id, "s": srow.id, "p": count[1] + 1, "origin": origin,
               "k": body.source_checkin_id, "r": source_revision, "f": body.carried_followup_id,
               "t": topic, "e": body.early, "tb": body.timebox_minutes, "b": session.principal_id}).scalar_one()
        connection.execute(text("UPDATE session SET version = version + 1 WHERE id = :s"), {"s": srow.id})
        audit(connection, request, session, "agenda.add", "agenda_item", item_id, 1, details={"origin": origin})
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


# ---- follow-ups, recaps, addenda and brief (P03-B4) ------------------------------------
#
# A follow-up raised from an agenda item is visible to a participant, its owner included, only while that
# item is visible to them today (its title may describe restricted work); others are visible to participants.
# A carried agenda item follows the same rule. Publishing freezes a recap snapshot (items, notes, statuses,
# milestones, follow-ups); readers see only the snapshot entries they may see today. Corrections are successor
# revisions; each revision keeps its own visibility, so the original stays readable to those allowed to read it.
# Addenda are kept apart from the recap. Nothing here records or derives attendance.

class FollowupCreate(Strict):
    owner_principal_id: uuid.UUID
    title: str = Field(max_length=280)
    due_on: Optional[date] = None
    agenda_item_id: Optional[uuid.UUID] = None
    decision: Optional[str] = Field(default=None, max_length=4000)
    item_expected_version: Optional[int] = Field(default=None, gt=0)

    @field_validator("title")
    @classmethod
    def title_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("blank")
        return value


class FollowupUpdate(Strict):
    expected_version: int = Field(gt=0)
    state: Literal["open", "done", "dropped"]


class RecapCreate(Strict):
    content: str = Field(max_length=8000)
    visibility: Literal["circle", "facilitators"] = "circle"
    milestone_item_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    supersedes_id: Optional[uuid.UUID] = None
    correction_reason: Optional[str] = Field(default=None, max_length=500)

    @field_validator("content")
    @classmethod
    def content_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("blank")
        return value

    @field_validator("correction_reason")
    @classmethod
    def reason_text(cls, value):
        value = (value or "").strip()
        return value or None


class AddendumCreate(Strict):
    content: str = Field(max_length=4000)
    scope: Literal["circle", "facilitators"] = "circle"
    source_checkin_id: Optional[uuid.UUID] = None

    @field_validator("content")
    @classmethod
    def content_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("blank")
        return value


FOLLOWUP_SQL = """
    SELECT f.*, owner.display_name AS owner_name, s.circle_id, s.starts_at AS session_starts_at
    FROM followup_item f
    JOIN principal owner ON owner.id = f.owner_principal_id
    JOIN session s ON s.org_id = f.org_id AND s.id = f.session_id
    WHERE f.org_id = :o
"""


def followup_visible(connection, session, followup_id, depth=0) -> bool:
    f = connection.execute(text(FOLLOWUP_SQL + " AND f.id = :f"), {"o": session.org_id, "f": followup_id}).first()
    if f is None:
        return False
    # Ownership alone never discloses a follow-up (P03 review, Finding B): one raised from an agenda item is
    # visible only while that item is visible to the reader today, owner included.
    if f.agenda_item_id is None:
        return True
    row = connection.execute(text(AGENDA_SQL + " AND a.id = :i"),
                             {"o": session.org_id, "s": f.session_id, "i": f.agenda_item_id}).first()
    if row is None:
        return False
    if row.origin == "carried":
        return depth < 5 and followup_visible(connection, session, row.carried_followup_id, depth + 1)
    projects = scope.visible_project_ids(connection, session.org_id, session.principal_id)
    return _item_visible(row, session.principal_id, projects)


def followup_view(f, me):
    return {"id": str(f.id), "title": f.title, "due_on": _iso(f.due_on), "state": f.state, "version": f.version,
            "owner": {"display_name": f.owner_name, "is_you": f.owner_principal_id == me},
            "agenda_item_id": str(f.agenda_item_id) if f.agenda_item_id else None,
            "session_id": str(f.session_id)}


def session_followups(connection, session, session_id):
    rows = connection.execute(text(FOLLOWUP_SQL + " AND f.session_id = :s ORDER BY f.created_at, f.id"),
                              {"o": session.org_id, "s": session_id}).all()
    return [f for f in rows if followup_visible(connection, session, f.id)]


def eligible_owners(connection, org_id, circle_id):
    rows = connection.execute(text(f"""
        SELECT DISTINCT p.id, p.display_name FROM principal p
        JOIN membership m ON m.principal_id = p.id AND m.org_id = :o AND m.status = 'active'
        WHERE p.id IN (SELECT principal_id FROM circle_member WHERE org_id = :o AND circle_id = :c AND left_at IS NULL
                       UNION SELECT principal_id FROM role_grant WHERE org_id = :o AND circle_id = :c
                         AND role IN ('facilitator','mentor') AND {scope.ACTIVE})
        ORDER BY p.display_name
    """), {"o": org_id, "c": circle_id}).all()
    return [{"principal_id": str(r.id), "display_name": r.display_name} for r in rows]


def carry_candidates(connection, session, srow):
    rows = connection.execute(text(FOLLOWUP_SQL + """
          AND s.circle_id = :c AND f.state = 'open' AND f.session_id <> :s
          AND NOT EXISTS (SELECT 1 FROM agenda_item a WHERE a.session_id = :s AND a.carried_followup_id = f.id)
        ORDER BY f.created_at DESC, f.id DESC LIMIT 50
    """), {"o": session.org_id, "c": srow.circle_id, "s": srow.id}).all()
    return [followup_view(f, session.principal_id) for f in rows if followup_visible(connection, session, f.id)]


def _session_row(connection, session, session_id):
    return connection.execute(text(SESSION_SQL + " AND s.id = :s"), {"o": session.org_id, "s": session_id}).first()


@router.post("/sessions/{session_id}/follow-ups", status_code=201)
def create_followup(session_id: str, body: FollowupCreate, request: Request,
                    session: SessionContext = Depends(require_session)):
    if body.decision is not None and (body.agenda_item_id is None or body.item_expected_version is None):
        raise ApiError(422, "INVALID_REQUEST", fields=["agenda_item_id", "item_expected_version"])
    sid = _authorize_facilitator_on(request, session, session_id, "followup.create")

    def handler(connection):
        srow = _locked_session(connection, request, session, sid, "followup.create", NOTES_OPEN)
        if scope.circle_participation(connection, session.org_id, body.owner_principal_id, srow.circle_id) is None:
            raise ApiError(422, "INVALID_REQUEST", fields=["owner_principal_id"])   # owner must be in the circle
        if body.agenda_item_id is not None:
            item = next((r for r in visible_agenda(connection, session, srow.id) if r.id == body.agenda_item_id), None)
            if item is None:
                raise ApiError(404, "NOT_FOUND")
            if body.decision is not None:     # the note and the follow-up are committed together
                check_version(body.item_expected_version, item.version)
                connection.execute(text("UPDATE agenda_item SET decision = :d, status = 'discussed', "
                                        "version = version + 1, updated_at = now() WHERE id = :i"),
                                   {"d": body.decision.strip() or None, "i": item.id})
        fid = connection.execute(text("""
            INSERT INTO followup_item(org_id, session_id, agenda_item_id, owner_principal_id, title, due_on,
                                      created_by)
            VALUES (:o, :s, :i, :w, :t, :d, :b) RETURNING id
        """), {"o": session.org_id, "s": srow.id, "i": body.agenda_item_id, "w": body.owner_principal_id,
               "t": body.title, "d": body.due_on, "b": session.principal_id}).scalar_one()
        audit(connection, request, session, "followup.create", "followup_item", fid, 1,
              details={"with_note": body.decision is not None})
        return 201, agenda_view(connection, session, _session_row(connection, session, srow.id))

    return run_command(request, session, body.model_dump(mode="json"), handler,
                       replay=_agenda_replay(session, sid))


@router.patch("/sessions/{session_id}/follow-ups/{followup_id}")
def update_followup(session_id: str, followup_id: str, body: FollowupUpdate, request: Request,
                    session: SessionContext = Depends(require_session)):
    fid = scope.parse_id(followup_id)

    def authorize(connection):
        srow = load_session(connection, session, session_id)
        f = connection.execute(text(FOLLOWUP_SQL + " AND f.id = :f AND f.session_id = :s"),
                               {"o": session.org_id, "f": fid, "s": srow.id}).first()
        if f is None or not followup_visible(connection, session, fid):
            raise ApiError(404, "NOT_FOUND")
        if f.owner_principal_id != session.principal_id and not is_facilitator(connection, session, srow.circle_id):
            audit_denied(request, session, "followup.update")
            raise ApiError(403, "FORBIDDEN")
        return f

    with engine.connect() as connection:
        authorize(connection)

    def handler(connection):
        connection.execute(text("SELECT 1 FROM followup_item WHERE id = :f FOR UPDATE"), {"f": fid})
        f = authorize(connection)
        check_version(body.expected_version, f.version)
        connection.execute(text("""
            UPDATE followup_item SET state = :st, version = version + 1,
                   closed_at = CASE WHEN :st = 'open' THEN NULL ELSE now() END WHERE id = :f
        """), {"st": body.state, "f": fid})
        audit(connection, request, session, "followup.update", "followup_item", fid, f.version + 1,
              details={"state": body.state})
        row = connection.execute(text(FOLLOWUP_SQL + " AND f.id = :f"), {"o": session.org_id, "f": fid}).first()
        return 200, followup_view(row, session.principal_id)

    def rebuild(connection, stored):
        row = connection.execute(text(FOLLOWUP_SQL + " AND f.id = :f"), {"o": session.org_id, "f": fid}).first()
        return followup_view(row, session.principal_id)

    return run_command(request, session, body.model_dump(mode="json") | {"followup": str(fid)}, handler,
                       replay=rebuild)


def _snapshot(connection, session, srow, milestone_ids):
    """Freeze every agenda item and follow-up of the session; readership is applied when it is read."""
    items = connection.execute(text(AGENDA_SQL + " ORDER BY a.position"), {"o": session.org_id, "s": srow.id}).all()
    followups = connection.execute(text(FOLLOWUP_SQL + " AND f.session_id = :s ORDER BY f.created_at, f.id"),
                                   {"o": session.org_id, "s": srow.id}).all()
    return {
        "items": [{"agenda_item_id": str(r.id), "origin": r.origin, "topic": r.topic, "decision": r.decision,
                   "status": r.status, "early": r.early,
                   "source_revision_id": str(r.source_revision_id) if r.source_revision_id else None,
                   "milestone": r.id in milestone_ids} for r in items],
        "followups": [{"followup_id": str(f.id), "title": f.title, "owner_name": f.owner_name,
                       "due_on": _iso(f.due_on), "state": f.state} for f in followups],
    }


@router.post("/sessions/{session_id}/recaps", status_code=201)
def create_recap(session_id: str, body: RecapCreate, request: Request,
                 session: SessionContext = Depends(require_session)):
    sid = _authorize_facilitator_on(request, session, session_id, "recap.create")

    def handler(connection):
        srow = _locked_session(connection, request, session, sid, "recap.create", {"closed", "published"})
        latest = connection.execute(text("SELECT id, content_version FROM recap_revision WHERE org_id = :o AND "
                                         "session_id = :s ORDER BY content_version DESC LIMIT 1"),
                                    {"o": session.org_id, "s": srow.id}).first()
        if latest is None and (body.supersedes_id or body.correction_reason):
            raise ApiError(422, "INVALID_REQUEST", fields=["supersedes_id", "correction_reason"])
        if latest is not None:
            if body.supersedes_id != latest.id:
                raise ApiError(409, "RECAP_CONFLICT", current_recap_id=str(latest.id),
                               current_version=latest.content_version)
            if not body.correction_reason:
                raise ApiError(422, "INVALID_REQUEST", fields=["correction_reason"])
        visible = {r.id: r for r in visible_agenda(connection, session, srow.id)}
        milestones = set(body.milestone_item_ids)
        if any(m not in visible or visible[m].origin != "async" for m in milestones):
            raise ApiError(422, "INVALID_REQUEST", fields=["milestone_item_ids"])   # shared updates only
        number = (latest.content_version if latest else 0) + 1
        recap_id = connection.execute(text("""
            INSERT INTO recap_revision(org_id, session_id, content_version, content, snapshot, visibility,
                                       supersedes_id, correction_reason, created_by)
            VALUES (:o, :s, :n, :c, CAST(:snap AS jsonb), :v, :sup, :r, :b) RETURNING id
        """), {"o": session.org_id, "s": srow.id, "n": number, "c": body.content,
               "snap": json.dumps(_snapshot(connection, session, srow, milestones)), "v": body.visibility,
               "sup": body.supersedes_id, "r": body.correction_reason, "b": session.principal_id}).scalar_one()
        connection.execute(text("UPDATE session SET version = version + 1 WHERE id = :s"), {"s": srow.id})
        audit(connection, request, session, "recap.create", "recap_revision", recap_id, number,
              details={"content_version": number, "correction": latest is not None})
        return 201, brief_view(connection, session, _session_row(connection, session, srow.id))

    return run_command(request, session, body.model_dump(mode="json"), handler,
                       replay=lambda connection, stored: brief_view(connection, session,
                                                                    _session_row(connection, session, sid)))


@router.post("/sessions/{session_id}/addenda", status_code=201)
def create_addendum(session_id: str, body: AddendumCreate, request: Request,
                    session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        sid = load_session(connection, session, session_id).id       # any circle participant

    def handler(connection):
        srow = load_session(connection, session, sid, lock=True)
        if srow.state != "published":
            raise ApiError(409, "BRIEF_NOT_PUBLISHED")
        recap = connection.execute(text("SELECT id, visibility FROM recap_revision WHERE org_id = :o AND "
                                        "session_id = :s ORDER BY content_version DESC LIMIT 1"),
                                   {"o": session.org_id, "s": srow.id}).first()
        if recap.visibility == "facilitators" and not is_facilitator(connection, session, srow.circle_id):
            raise ApiError(404, "NOT_FOUND")
        source_revision = None
        if body.source_checkin_id is not None:      # attach one of your own shared updates in this circle
            k = connection.execute(text("""
                SELECT k.latest_revision_id, k.circle_id, k.status, r.visibility FROM checkin k
                JOIN checkin_revision r ON r.org_id = k.org_id AND r.id = k.latest_revision_id
                WHERE k.org_id = :o AND k.id = :k AND k.author_principal_id = :me
            """), {"o": session.org_id, "k": body.source_checkin_id, "me": session.principal_id}).first()
            if (k is None or k.circle_id != srow.circle_id or k.status not in ("submitted", "corrected")
                    or k.visibility != "circle"):
                raise ApiError(404, "NOT_FOUND")
            source_revision = k.latest_revision_id
        addendum_id = connection.execute(text("""
            INSERT INTO session_addendum(org_id, session_id, recap_id, author_principal_id, content, scope,
                                         source_checkin_id, source_revision_id)
            VALUES (:o, :s, :r, :a, :c, :sc, :k, :kr) RETURNING id
        """), {"o": session.org_id, "s": srow.id, "r": recap.id, "a": session.principal_id, "c": body.content,
               "sc": body.scope, "k": body.source_checkin_id if source_revision else None,
               "kr": source_revision}).scalar_one()
        audit(connection, request, session, "addendum.create", "session_addendum", addendum_id, 1,
              details={"scope": body.scope, "with_update": source_revision is not None})
        return 201, brief_view(connection, session, _session_row(connection, session, srow.id))

    return run_command(request, session, body.model_dump(mode="json"), handler,
                       replay=lambda connection, stored: brief_view(connection, session,
                                                                    _session_row(connection, session, sid)))


ADDENDA_SQL = """
    SELECT d.*, author.display_name AS author_name, k.status AS checkin_status, k.project_ref_id,
           r.summary AS source_summary, lr.visibility AS current_visibility
    FROM session_addendum d
    JOIN principal author ON author.id = d.author_principal_id
    LEFT JOIN checkin k ON k.org_id = d.org_id AND k.id = d.source_checkin_id
    LEFT JOIN checkin_revision r ON r.org_id = d.org_id AND r.id = d.source_revision_id
    LEFT JOIN checkin_revision lr ON lr.org_id = k.org_id AND lr.id = k.latest_revision_id
    WHERE d.org_id = :o AND d.session_id = :s
"""


def _addendum_visible(d, me, facilitator, projects):
    if d.author_principal_id == me:
        return True
    if d.scope == "facilitators" and not facilitator:
        return False
    if d.source_checkin_id is not None:    # an attached update must still be readable
        return (d.checkin_status in ("submitted", "corrected") and d.current_visibility == "circle"
                and (d.project_ref_id is None or d.project_ref_id in projects))
    return True


def brief_view(connection, session, srow, addenda_after=(None, None), addenda_limit=50):
    """The catch-up brief: published recap (or a facilitator's preview), permitted milestones and items,
    follow-ups, the viewer's own open commitments in the circle, and addenda. Readership first."""
    me = session.principal_id
    facilitator = is_facilitator(connection, session, srow.circle_id)
    revisions = connection.execute(text("""
        SELECT r.*, p.display_name AS author_name FROM recap_revision r JOIN principal p ON p.id = r.created_by
        WHERE r.org_id = :o AND r.session_id = :s ORDER BY r.content_version
    """), {"o": session.org_id, "s": srow.id}).all()
    published = srow.state == "published"
    if not published and not facilitator:
        raise ApiError(409, "BRIEF_NOT_PUBLISHED")
    latest = revisions[-1] if revisions else None
    if latest is not None and latest.visibility == "facilitators" and not facilitator:
        raise ApiError(404, "NOT_FOUND")
    projects = scope.visible_project_ids(connection, session.org_id, me)
    rows = {r.id: r for r in visible_agenda(connection, session, srow.id)}
    items, milestones = [], []
    if latest is not None:
        frozen = [i for i in latest.snapshot.get("items", []) if uuid.UUID(i["agenda_item_id"]) in rows]
        links = _links(connection, session.org_id, [rows[uuid.UUID(i["agenda_item_id"])].source_revision_id
                                                     for i in frozen if i["origin"] == "async"])
        for number, i in enumerate(frozen, start=1):
            view = item_view(rows[uuid.UUID(i["agenda_item_id"])], number, me, links)
            view.update({"topic": i["topic"], "decision": i["decision"], "status": i["status"], "early": i["early"],
                         "milestone": i["milestone"]})
            view.pop("version", None)
            items.append(view)
            if i["milestone"]:
                milestones.append(view)
    followups = []
    if latest is not None:
        current = {f.id: f for f in session_followups(connection, session, srow.id)}
        for f in latest.snapshot.get("followups", []):
            row = current.get(uuid.UUID(f["followup_id"]))
            if row is not None:
                followups.append(followup_view(row, me) | {"state_at_recap": f["state"]})
    mine = connection.execute(text(FOLLOWUP_SQL + """
          AND s.circle_id = :c AND f.owner_principal_id = :me AND f.state = 'open'
        ORDER BY f.due_on NULLS LAST, f.created_at LIMIT 50
    """), {"o": session.org_id, "c": srow.circle_id, "me": me}).all()
    mine = [f for f in mine if followup_visible(connection, session, f.id)]
    adds = connection.execute(text(ADDENDA_SQL + """
          AND (CAST(:m AS timestamptz) IS NULL OR (d.created_at, d.id) > (CAST(:m AS timestamptz), CAST(:i AS uuid)))
        ORDER BY d.created_at, d.id
    """), {"o": session.org_id, "s": srow.id, "m": addenda_after[0], "i": addenda_after[1]}).all()
    adds = [d for d in adds if _addendum_visible(d, me, facilitator, projects)]
    page = adds[:addenda_limit]

    # Each stored revision keeps its own visibility (P03 review, Finding A). A reader gets only the revisions
    # they may read, numbered 1..n within what they can read, so a hidden version leaves no content, reason,
    # date or version number behind. A correction reason is shown only when the version it corrects is
    # readable too. A broader successor never opens up its predecessor. Stored history is unchanged.
    readable = [r for r in revisions if facilitator or r.visibility == "circle"]
    number = {r.id: n for n, r in enumerate(readable, start=1)}

    def recap_view(r):
        return {"id": str(r.id), "content_version": number[r.id], "content": r.content,
                "visibility": r.visibility, "created_at": _iso(r.created_at), "author": r.author_name,
                "correction_reason": r.correction_reason if r.supersedes_id in number else None}

    return {
        "status": "published" if published else "preview",
        "session": session_view(connection, session, srow),
        "recap": recap_view(latest) if latest else None,
        "original_recap": recap_view(readable[0]) if len(readable) > 1 else None,
        "revisions": [{"content_version": number[r.id], "created_at": _iso(r.created_at),
                       "correction_reason": r.correction_reason if r.supersedes_id in number else None}
                      for r in readable],
        "items": items, "milestones": milestones, "followups": followups,
        "my_open_followups": [followup_view(f, me) for f in mine],
        "addenda": [{"id": str(d.id), "content": d.content, "scope": d.scope, "created_at": _iso(d.created_at),
                     "author": {"display_name": d.author_name, "is_you": d.author_principal_id == me},
                     "recap_version_at_time": number.get(d.recap_id),
                     "attached_update": ({"checkin_id": str(d.source_checkin_id), "summary": d.source_summary}
                                         if d.source_checkin_id else None)} for d in page],
        "addenda_next_cursor": (_encode_cursor(page[-1].created_at, page[-1].id)
                                if len(adds) > addenda_limit else None),
        "attendance": "not recorded",
    }


@router.get("/sessions/{session_id}/brief")
def get_brief(session_id: str, session: SessionContext = Depends(require_session),
              addenda_cursor: Optional[str] = None, addenda_limit: int = Query(50, ge=1, le=100)):
    after = _decode_cursor(addenda_cursor)
    with engine.connect() as connection:
        return brief_view(connection, session, load_session(connection, session, session_id), after, addenda_limit)


# ---- circle cadence (GAP-005, approved bounded addition) --------------------------------
#
# PATCH /circles/{id}/cadence updates the cadence of the EXISTING circle resource and increments its
# cadence_version. Org administrators (organizational scheduling policy) and facilitators of that circle may
# change it. Changing the cadence never alters existing sessions: each keeps its start time and the
# cadence_version it was generated from. Admin access here grants nothing else (agenda, recap and
# contributions stay participant-only).

class CadenceUpdate(Strict):
    expected_cadence_version: int = Field(gt=0)
    frequency: Literal["weekly", "fortnightly", "monthly"]
    weekday: int = Field(ge=0, le=6)
    local_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


def _cadence_view(row):
    return {"id": str(row.id), "name": row.name, "timezone": row.timezone, "cadence": row.cadence,
            "cadence_version": row.cadence_version}


def _authorize_cadence(connection, request, session, circle_id):
    if scope.circle_access(connection, session.org_id, session.principal_id, circle_id) is None:
        raise ApiError(404, "NOT_FOUND")
    if not (scope.is_org_admin(connection, session.org_id, session.principal_id)
            or is_facilitator(connection, session, circle_id)):
        audit_denied(request, session, "circle.cadence_update")
        raise ApiError(403, "FORBIDDEN")


@router.patch("/circles/{circle_id}/cadence")
def update_cadence(circle_id: str, body: CadenceUpdate, request: Request,
                   session: SessionContext = Depends(require_session)):
    cid = scope.parse_id(circle_id)
    with engine.connect() as connection:
        _authorize_cadence(connection, request, session, cid)

    def handler(connection):
        _authorize_cadence(connection, request, session, cid)
        row = connection.execute(text("SELECT * FROM circle WHERE org_id = :o AND id = :c FOR UPDATE"),
                                 {"o": session.org_id, "c": cid}).first()
        if body.expected_cadence_version != row.cadence_version:
            raise ApiError(409, "VERSION_CONFLICT", current_version=row.cadence_version)
        cadence = {"frequency": body.frequency, "weekday": body.weekday, "local_time": body.local_time}
        row = connection.execute(text("""
            UPDATE circle SET cadence = CAST(:c AS jsonb), cadence_version = cadence_version + 1
            WHERE id = :i RETURNING *
        """), {"c": json.dumps(cadence), "i": cid}).first()
        audit(connection, request, session, "circle.cadence_update", "circle", cid, row.cadence_version,
              details={"cadence_version": row.cadence_version})
        return 200, _cadence_view(row)

    def rebuild(connection, stored):
        return _cadence_view(connection.execute(text("SELECT * FROM circle WHERE org_id = :o AND id = :c"),
                                                {"o": session.org_id, "c": cid}).first())

    return run_command(request, session, body.model_dump(mode="json") | {"circle": str(cid)}, handler,
                       replay=rebuild)
