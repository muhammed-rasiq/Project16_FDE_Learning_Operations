"""P02 API: FDE check-ins with immutable revisions and scoped evidence references (all under /api/v1).

Routes
  POST /check-ins                      create (draft or submitted) in today's window of the circle
  GET  /check-ins/mine                 the caller's own check-ins, cursor-paginated
  POST /check-ins/{id}/revisions       new immutable revision; expected_revision required
  POST /check-ins/{id}/withdraw        withdraw; expected_revision required
  GET  /check-ins/{id}/history         current projection + revisions the caller may see, cursor-paginated
  GET  /pulse?circle_id&as_of&days     circle pulse for a window of days, scoped before counting

Visibility (checked on every read and write, before lookup results or counts are returned)
- The author always sees their own check-in, every revision, drafts and withdrawn state.
- Anyone else sees a check-in only when ALL hold; otherwise 404, identical to "does not exist":
    status is submitted or corrected (never draft, never withdrawn);
    they participate in the circle (member, facilitator or mentor; org admin alone is not enough);
    with project context, they hold a current grant on that project;
    the current revision has circle visibility (a private current revision hides the whole check-in).
  Their history lists only submitted, circle-visible revisions, without revision numbers or versions,
  so a private or draft revision cannot be inferred from gaps.
- Project titles and evidence links are shown only to viewers holding a current project grant,
  including the author after a grant is revoked.
- Writing requires circle participation and, with project context, contribute or manage rights.

Audit rows record the action, target, version, revision number and status; never summary, detail,
intent, visibility or links.
"""
import base64
import json
import re
import uuid
from datetime import date, datetime
from typing import Literal, Optional
from urllib.parse import parse_qsl, urlsplit

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from app import scope
from app.commands import audit, audit_denied, run_command
from app.db import engine
from app.errors import ApiError
from app.identity import SessionContext, require_session

router = APIRouter(prefix="/api/v1", tags=["p02"])

Intent = Literal["learning", "achievement", "help", "discussion", "experience"]
Visibility = Literal["circle", "private"]
WRITE_RIGHTS = {"contribute", "manage"}
SHARED = ("submitted", "corrected")
MAX_LINKS = 3
CREDENTIAL_PARAM = re.compile(r"(token|key|secret|password|passwd|pwd|auth|sig|signature|credential|session)",
                              re.IGNORECASE)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _safe_link(value: str) -> str:
    """Plain https repository link: a host, no user-info, no whitespace, no credential-like query.

    The link is stored as an opaque reference and never fetched by the server.
    """
    if not isinstance(value, str) or len(value) > 2048 or re.search(r"\s", value):
        raise ValueError("invalid link")
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.hostname or "@" in parts.netloc:
        raise ValueError("invalid link")
    if any(CREDENTIAL_PARAM.search(name) for name, _ in parse_qsl(parts.query, keep_blank_values=True)):
        raise ValueError("invalid link")
    return value


class Content(Strict):
    summary: str = Field(max_length=280)
    detail: Optional[str] = Field(default=None, max_length=4000)
    intent: Optional[Intent] = None
    visibility: Visibility = "circle"
    evidence_links: list[str] = Field(default_factory=list, max_length=MAX_LINKS)
    submit: bool = True

    @field_validator("summary")
    @classmethod
    def summary_not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("blank")
        return value

    @field_validator("detail")
    @classmethod
    def detail_or_none(cls, value):
        value = (value or "").strip()
        return value or None

    @field_validator("evidence_links")
    @classmethod
    def links(cls, values):
        checked = [_safe_link(v) for v in values]
        if len(set(checked)) != len(checked):
            raise ValueError("duplicate")
        return checked


class CheckinCreate(Content):
    circle_id: uuid.UUID
    project_ref_id: Optional[uuid.UUID] = None


class RevisionCreate(Content):
    expected_revision: int = Field(gt=0)


class Withdraw(Strict):
    expected_revision: int = Field(gt=0)


# ---- cursors -------------------------------------------------------------------

def _encode_cursor(moment: datetime, row_id) -> str:
    raw = json.dumps([moment.isoformat(), str(row_id)]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: Optional[str]):
    if not cursor:
        return None, None
    try:
        moment, row_id = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        return datetime.fromisoformat(moment), uuid.UUID(row_id)
    except (ValueError, TypeError):
        raise ApiError(422, "INVALID_REQUEST", fields=["cursor"]) from None


def _iso(value):
    return value.isoformat() if isinstance(value, (datetime, date)) else value


# ---- loading and visibility ------------------------------------------------------

CHECKIN_SQL = """
    SELECT k.id, k.org_id, k.circle_id, k.project_ref_id, k.author_principal_id, k.window_key, k.status,
           k.latest_revision_id, k.version, k.created_at, k.updated_at, k.withdrawn_at,
           c.name AS circle_name, c.timezone,
           pr.external_key, pr.title AS project_title, pr.classification AS project_classification,
           author.display_name AS author_name,
           r.revision_number, r.summary, r.detail, r.intent, r.visibility, r.created_at AS revised_at,
           r.submitted_at, ((r.created_at AT TIME ZONE c.timezone)::date > k.window_key) AS late
    FROM checkin k
    JOIN circle c ON c.org_id = k.org_id AND c.id = k.circle_id
    JOIN principal author ON author.id = k.author_principal_id
    LEFT JOIN project_ref pr ON pr.org_id = k.org_id AND pr.id = k.project_ref_id
    JOIN checkin_revision r ON r.org_id = k.org_id AND r.id = k.latest_revision_id
    WHERE k.org_id = :o
"""

REVISION_SQL = """
    SELECT r.id, r.revision_number, r.summary, r.detail, r.intent, r.visibility, r.created_at, r.submitted_at,
           ((r.created_at AT TIME ZONE c.timezone)::date > k.window_key) AS late
    FROM checkin_revision r
    JOIN checkin k ON k.org_id = r.org_id AND k.id = r.checkin_id
    JOIN circle c ON c.org_id = k.org_id AND c.id = k.circle_id
    WHERE r.org_id = :o AND r.checkin_id = :k
"""


def _project_visible(connection, session, row) -> bool:
    if row.project_ref_id is None:
        return False
    return scope.project_access(connection, session.org_id, session.principal_id, row.project_ref_id) is not None


def _relation(connection, session, row):
    """'author', 'viewer' or None (None must be reported as 404)."""
    if row.author_principal_id == session.principal_id:
        return "author"
    if row.status not in SHARED or row.visibility != "circle":
        return None
    if scope.circle_participation(connection, session.org_id, session.principal_id, row.circle_id) is None:
        return None
    if row.project_ref_id is not None and not _project_visible(connection, session, row):
        return None
    return "viewer"


def _load(connection, session, raw_id, lock=False):
    checkin_id = scope.parse_id(raw_id)
    if lock:
        # Lock the aggregate row on its own, then read the joined view in a new statement: under READ
        # COMMITTED a locking join would re-check against the old revision and drop the row after a
        # concurrent edit, turning the expected 409 into a 404.
        connection.execute(text("SELECT 1 FROM checkin WHERE org_id = :o AND id = :k FOR UPDATE"),
                           {"o": session.org_id, "k": checkin_id})
    row = connection.execute(text(CHECKIN_SQL + " AND k.id = :k"), {"o": session.org_id, "k": checkin_id}).first()
    if row is None:
        raise ApiError(404, "NOT_FOUND")
    relation = _relation(connection, session, row)
    if relation is None:
        raise ApiError(404, "NOT_FOUND")
    return row, relation


def _evidence(connection, org_id, revision_ids):
    if not revision_ids:
        return {}
    rows = connection.execute(text("""
        SELECT revision_id, opaque_reference, classification FROM scoped_evidence_ref
        WHERE org_id = :o AND revision_id = ANY(:r) ORDER BY created_at, id
    """), {"o": org_id, "r": list(revision_ids)}).all()
    links = {}
    for e in rows:
        links.setdefault(e.revision_id, []).append({"url": e.opaque_reference, "classification": e.classification})
    return links


def _audience(row, project_visible):
    if row.visibility == "private":
        return {"kind": "private", "description": "Only you"}
    project = None
    if row.project_ref_id is not None:  # never name a project the viewer can no longer see
        project = f"{row.external_key} {row.project_title}" if project_visible else "a project you cannot see"
    description = f"Members, facilitators and mentors of {row.circle_name}"
    if project:
        description += f" who also have access to {project}"
    return {"kind": "circle", "circle_name": row.circle_name, "requires_project": project,
            "description": description}


def _view(connection, session, row, relation):
    project_visible = _project_visible(connection, session, row)
    links = _evidence(connection, session.org_id, [row.latest_revision_id]).get(row.latest_revision_id, [])
    current = {"summary": row.summary, "detail": row.detail, "intent": row.intent,
               "submitted_at": _iso(row.submitted_at), "late": row.late,
               "evidence_links": links if project_visible else []}
    view = {
        "id": str(row.id),
        "circle": {"id": str(row.circle_id), "name": row.circle_name, "timezone": row.timezone},
        "project": ({"id": str(row.project_ref_id), "external_key": row.external_key, "title": row.project_title}
                    if project_visible else None),
        "window_key": _iso(row.window_key),
        "author": {"display_name": row.author_name, "is_you": relation == "author"},
        "current": current,
    }
    if relation == "author":
        current.update({"revision": row.revision_number, "visibility": row.visibility,
                        "revised_at": _iso(row.revised_at)})
        view.update({"status": row.status, "version": row.version, "created_at": _iso(row.created_at),
                     "updated_at": _iso(row.updated_at), "withdrawn_at": _iso(row.withdrawn_at),
                     "project_hidden": row.project_ref_id is not None and not project_visible,
                     "audience": _audience(row, project_visible)})
    return view


def _deny(request, session, action, code=403, error="FORBIDDEN"):
    audit_denied(request, session, action)
    raise ApiError(code, error)


def _require_write_scope(connection, request, session, circle_id, project_ref_id, action):
    """Circle participation plus contribute rights on the project, if any."""
    if scope.circle_participation(connection, session.org_id, session.principal_id, circle_id) is None:
        if scope.circle_access(connection, session.org_id, session.principal_id, circle_id) is None:
            raise ApiError(404, "NOT_FOUND")
        _deny(request, session, action)
    if project_ref_id is not None:
        rights = scope.project_access(connection, session.org_id, session.principal_id, project_ref_id)
        if rights is None:
            raise ApiError(404, "NOT_FOUND")
        if rights not in WRITE_RIGHTS:
            _deny(request, session, action)


def _add_revision(connection, session, checkin_id, number, previous_id, body: Content, submitted: bool,
                  classification):
    revision_id = connection.execute(text("""
        INSERT INTO checkin_revision(org_id, checkin_id, previous_revision_id, revision_number, summary, detail,
                                     intent, visibility, submitted_at)
        VALUES (:o, :k, :prev, :n, :s, :d, :i, :v, CASE WHEN :sub THEN now() END) RETURNING id
    """), {"o": session.org_id, "k": checkin_id, "prev": previous_id, "n": number, "s": body.summary,
           "d": body.detail, "i": body.intent, "v": body.visibility, "sub": submitted}).scalar_one()
    for link in body.evidence_links:
        connection.execute(text("""
            INSERT INTO scoped_evidence_ref(org_id, revision_id, type, opaque_reference, classification)
            VALUES (:o, :r, 'repository_link', :l, :c)
        """), {"o": session.org_id, "r": revision_id, "l": link, "c": classification})
    return revision_id


def _reload(connection, session, checkin_id):
    row = connection.execute(text(CHECKIN_SQL + " AND k.id = :k"), {"o": session.org_id, "k": checkin_id}).first()
    return _view(connection, session, row, "author")


def _replay(session):
    """Replayed responses show the check-in as it is now, projected with the caller's current access."""
    def rebuild(connection, stored):
        return _reload(connection, session, uuid.UUID(stored["id"]))
    return rebuild


def _authorize_author_write(request, session, checkin_id, action, scope_required=True):
    """Authorization that must pass before a revise/withdraw command or its replay is answered."""
    with engine.connect() as connection:
        row, relation = _load(connection, session, checkin_id)
        if relation != "author":
            _deny(request, session, action)
        if scope_required:
            _require_write_scope(connection, request, session, row.circle_id, row.project_ref_id, action)


# ---- routes ----------------------------------------------------------------------
# Every command authorizes before run_command, so an identical replay is refused exactly like a fresh
# request once access is gone; the handlers check again inside their transaction.

@router.post("/check-ins", status_code=201)
def create_checkin(body: CheckinCreate, request: Request, session: SessionContext = Depends(require_session)):
    if body.evidence_links and body.project_ref_id is None:
        raise ApiError(422, "INVALID_REQUEST", fields=["evidence_links"])  # links belong to a project context
    with engine.connect() as connection:
        _require_write_scope(connection, request, session, body.circle_id, body.project_ref_id, "checkin.create")

    def handler(connection):
        _require_write_scope(connection, request, session, body.circle_id, body.project_ref_id, "checkin.create")
        window = connection.execute(text(
            "SELECT (now() AT TIME ZONE timezone)::date FROM circle WHERE org_id = :o AND id = :c"),
            {"o": session.org_id, "c": body.circle_id}).scalar_one()
        existing = connection.execute(text("""
            SELECT id FROM checkin WHERE org_id = :o AND circle_id = :c AND author_principal_id = :a
               AND window_key = :w AND project_ref_id IS NOT DISTINCT FROM :p AND status <> 'withdrawn'
        """), {"o": session.org_id, "c": body.circle_id, "a": session.principal_id, "w": window,
               "p": body.project_ref_id}).scalar_one_or_none()
        if existing is not None:
            raise ApiError(409, "CHECKIN_EXISTS", checkin_id=str(existing))
        classification = None
        if body.project_ref_id is not None:
            classification = connection.execute(text(
                "SELECT classification FROM project_ref WHERE org_id = :o AND id = :p"),
                {"o": session.org_id, "p": body.project_ref_id}).scalar_one()
        status = "submitted" if body.submit else "draft"
        checkin_id = connection.execute(text("""
            INSERT INTO checkin(org_id, circle_id, project_ref_id, author_principal_id, window_key, status)
            VALUES (:o, :c, :p, :a, :w, :s) RETURNING id
        """), {"o": session.org_id, "c": body.circle_id, "p": body.project_ref_id, "a": session.principal_id,
               "w": window, "s": status}).scalar_one()
        revision_id = _add_revision(connection, session, checkin_id, 1, None, body, body.submit, classification)
        connection.execute(text("UPDATE checkin SET latest_revision_id = :r WHERE id = :k"),
                           {"r": revision_id, "k": checkin_id})
        audit(connection, request, session, "checkin.create", "checkin", checkin_id, 1,
              details={"revision": 1, "status": status})
        return 201, _reload(connection, session, checkin_id)

    return run_command(request, session, body.model_dump(mode="json"), handler, replay=_replay(session))


@router.get("/check-ins/mine")
def my_checkins(session: SessionContext = Depends(require_session), circle_id: Optional[str] = None,
                cursor: Optional[str] = None, limit: int = Query(20, ge=1, le=100)):
    after_moment, after_id = _decode_cursor(cursor)
    circle = scope.parse_id(circle_id) if circle_id else None
    with engine.connect() as connection:
        rows = connection.execute(text(CHECKIN_SQL + """
              AND k.author_principal_id = :me
              AND (CAST(:circle AS uuid) IS NULL OR k.circle_id = CAST(:circle AS uuid))
              AND (CAST(:m AS timestamptz) IS NULL
                   OR (k.updated_at, k.id) < (CAST(:m AS timestamptz), CAST(:i AS uuid)))
            ORDER BY k.updated_at DESC, k.id DESC LIMIT :limit
        """), {"o": session.org_id, "me": session.principal_id, "circle": circle, "m": after_moment,
               "i": after_id, "limit": limit + 1}).all()
        items = [_view(connection, session, row, "author") for row in rows[:limit]]
    next_cursor = _encode_cursor(rows[limit - 1].updated_at, rows[limit - 1].id) if len(rows) > limit else None
    return {"items": items, "next_cursor": next_cursor}


@router.post("/check-ins/{checkin_id}/revisions", status_code=201)
def add_revision(checkin_id: str, body: RevisionCreate, request: Request,
                 session: SessionContext = Depends(require_session)):
    _authorize_author_write(request, session, checkin_id, "checkin.revise")

    def handler(connection):
        row, relation = _load(connection, session, checkin_id, lock=True)
        if relation != "author":
            _deny(request, session, "checkin.revise")
        if row.status == "withdrawn":
            raise ApiError(409, "CHECKIN_WITHDRAWN")
        if body.expected_revision != row.revision_number:
            raise ApiError(409, "REVISION_CONFLICT", current_revision=row.revision_number)
        if row.status != "draft" and not body.submit:
            raise ApiError(409, "ALREADY_SUBMITTED")
        if body.evidence_links and row.project_ref_id is None:
            raise ApiError(422, "INVALID_REQUEST", fields=["evidence_links"])
        _require_write_scope(connection, request, session, row.circle_id, row.project_ref_id, "checkin.revise")
        status = "draft" if not body.submit else ("submitted" if row.status == "draft" else "corrected")
        number = row.revision_number + 1
        revision_id = _add_revision(connection, session, row.id, number, row.latest_revision_id, body,
                                    body.submit, row.project_classification)
        version = connection.execute(text("""
            UPDATE checkin SET latest_revision_id = :r, status = :s, version = version + 1, updated_at = now()
            WHERE id = :k RETURNING version
        """), {"r": revision_id, "s": status, "k": row.id}).scalar_one()
        audit(connection, request, session, "checkin.revise", "checkin", row.id, version,
              details={"revision": number, "status": status})
        return 201, _reload(connection, session, row.id)

    return run_command(request, session, body.model_dump(mode="json"), handler, replay=_replay(session))


@router.post("/check-ins/{checkin_id}/withdraw")
def withdraw_checkin(checkin_id: str, body: Withdraw, request: Request,
                     session: SessionContext = Depends(require_session)):
    # Ownership-based exception (GAP-009, approved): the author may withdraw after losing circle or project
    # access. It grants nothing else: no editing, and the response hides project title and links.
    _authorize_author_write(request, session, checkin_id, "checkin.withdraw", scope_required=False)

    def handler(connection):
        row, relation = _load(connection, session, checkin_id, lock=True)
        if relation != "author":
            _deny(request, session, "checkin.withdraw")
        if row.status == "withdrawn":
            raise ApiError(409, "CHECKIN_WITHDRAWN")
        if body.expected_revision != row.revision_number:
            raise ApiError(409, "REVISION_CONFLICT", current_revision=row.revision_number)
        # Withdrawal is always allowed to the author, even after losing circle or project access.
        version = connection.execute(text("""
            UPDATE checkin SET status = 'withdrawn', withdrawn_at = now(), version = version + 1, updated_at = now()
            WHERE id = :k RETURNING version
        """), {"k": row.id}).scalar_one()
        audit(connection, request, session, "checkin.withdraw", "checkin", row.id, version,
              details={"revision": row.revision_number, "status": "withdrawn"})
        return 200, _reload(connection, session, row.id)

    return run_command(request, session, body.model_dump(mode="json"), handler, replay=_replay(session))


@router.get("/check-ins/{checkin_id}/history")
def checkin_history(checkin_id: str, session: SessionContext = Depends(require_session),
                    cursor: Optional[str] = None, limit: int = Query(20, ge=1, le=100)):
    after_moment, after_id = _decode_cursor(cursor)
    with engine.connect() as connection:
        row, relation = _load(connection, session, checkin_id)
        shared_only = "" if relation == "author" else " AND r.visibility = 'circle' AND r.submitted_at IS NOT NULL"
        rows = connection.execute(text(REVISION_SQL + shared_only + """
              AND (CAST(:m AS timestamptz) IS NULL
                   OR (r.created_at, r.id) > (CAST(:m AS timestamptz), CAST(:i AS uuid)))
            ORDER BY r.created_at, r.id LIMIT :limit
        """), {"o": session.org_id, "k": row.id, "m": after_moment, "i": after_id, "limit": limit + 1}).all()
        page = rows[:limit]
        project_visible = _project_visible(connection, session, row)
        links = _evidence(connection, session.org_id, [r.id for r in page]) if project_visible else {}
        items = []
        for r in page:
            item = {"summary": r.summary, "detail": r.detail, "intent": r.intent,
                    "submitted_at": _iso(r.submitted_at), "late": r.late, "evidence_links": links.get(r.id, [])}
            if relation == "author":
                item.update({"revision": r.revision_number, "visibility": r.visibility,
                             "revised_at": _iso(r.created_at)})
            items.append(item)
        view = _view(connection, session, row, relation)
    next_cursor = _encode_cursor(page[-1].created_at, page[-1].id) if len(rows) > limit else None
    return {"checkin": view, "items": items, "next_cursor": next_cursor}


# ---- /pulse ------------------------------------------------------------------------
#
# The pulse is the circle's shared projection for a window of days. Scope is applied in the query
# itself, BEFORE anything is counted or paginated: only submitted/corrected check-ins whose current
# revision is circle-visible, in this circle, either general or about a project the viewer holds a
# current grant on. Drafts, private reflections and withdrawn updates never enter the items or counts,
# including the viewer's own. Counts describe what the viewer can see; nothing is said about who did
# not share, and no per-person totals exist.

PULSE_FILTER = """
    FROM checkin k
    JOIN checkin_revision r ON r.org_id = k.org_id AND r.id = k.latest_revision_id
    JOIN circle c ON c.org_id = k.org_id AND c.id = k.circle_id
    JOIN principal author ON author.id = k.author_principal_id
    LEFT JOIN project_ref pr ON pr.org_id = k.org_id AND pr.id = k.project_ref_id
    WHERE k.org_id = :o AND k.circle_id = :c
      AND k.status IN ('submitted', 'corrected') AND r.visibility = 'circle'
      AND k.window_key BETWEEN :from AND :to
      AND (k.project_ref_id IS NULL OR k.project_ref_id = ANY(CAST(:projects AS uuid[])))
"""
COVERAGE_NOTE = ("Includes only contributions you are allowed to see. Coverage reflects what was shared, "
                 "not who attended; not sharing is never scored.")


def collect_pulse(connection, org_id, principal_id, circle_id, date_from, date_to, after=(None, None), limit=20):
    """Scoped pulse for one viewer. Caller must already have checked circle participation."""
    projects = list(scope.visible_project_ids(connection, org_id, principal_id))
    params = {"o": org_id, "c": circle_id, "from": date_from, "to": date_to, "projects": projects}
    coverage = connection.execute(text(
        "SELECT pr.id, pr.external_key, pr.title, count(*) AS n " + PULSE_FILTER +
        " GROUP BY pr.id, pr.external_key, pr.title ORDER BY pr.external_key NULLS FIRST"), params).all()
    rows = connection.execute(text("""
        SELECT k.id, k.project_ref_id, k.window_key, k.status, k.updated_at, k.author_principal_id,
               k.latest_revision_id, pr.external_key, pr.title AS project_title, author.display_name,
               r.summary, r.detail, r.intent, r.created_at AS revised_at,
               ((r.created_at AT TIME ZONE c.timezone)::date > k.window_key) AS late
    """ + PULSE_FILTER + """
          AND (CAST(:m AS timestamptz) IS NULL
               OR (k.updated_at, k.id) < (CAST(:m AS timestamptz), CAST(:i AS uuid)))
        ORDER BY k.updated_at DESC, k.id DESC LIMIT :limit
    """), params | {"m": after[0], "i": after[1], "limit": limit + 1}).all()
    page = rows[:limit]
    links = _evidence(connection, org_id, [r.latest_revision_id for r in page if r.project_ref_id])
    items = [{
        "id": str(r.id),
        "author": {"display_name": r.display_name, "is_you": r.author_principal_id == principal_id},
        "project": ({"id": str(r.project_ref_id), "external_key": r.external_key, "title": r.project_title}
                    if r.project_ref_id else None),
        "window_key": _iso(r.window_key), "intent": r.intent, "summary": r.summary,
        "has_detail": r.detail is not None, "corrected": r.status == "corrected", "late": r.late,
        "updated_at": _iso(r.revised_at), "evidence_links": links.get(r.latest_revision_id, []),
    } for r in page]
    return {
        "coverage": {
            "visible_contributions": sum(row.n for row in coverage),
            "general": next((row.n for row in coverage if row.id is None), 0),
            "projects": [{"id": str(row.id), "external_key": row.external_key, "title": row.title,
                          "visible_contributions": row.n} for row in coverage if row.id is not None],
            "note": COVERAGE_NOTE,
        },
        "items": items,
        "next_cursor": _encode_cursor(page[-1].updated_at, page[-1].id) if len(rows) > limit else None,
    }


@router.get("/pulse")
def pulse(request: Request, circle_id: str, session: SessionContext = Depends(require_session),
          as_of: Optional[date] = None, days: int = Query(7, ge=1, le=31), cursor: Optional[str] = None,
          limit: int = Query(20, ge=1, le=100)):
    after = _decode_cursor(cursor)
    circle = scope.parse_id(circle_id)
    with engine.connect() as connection:
        if scope.circle_participation(connection, session.org_id, session.principal_id, circle) is None:
            if scope.circle_access(connection, session.org_id, session.principal_id, circle) is None:
                raise ApiError(404, "NOT_FOUND")
            _deny(request, session, "pulse.read")  # e.g. org admin without a circle role
        info = connection.execute(text(
            "SELECT name, timezone, (now() AT TIME ZONE timezone)::date AS today FROM circle "
            "WHERE org_id = :o AND id = :c"), {"o": session.org_id, "c": circle}).first()
        as_of = as_of or info.today
        if as_of > info.today:
            raise ApiError(422, "INVALID_REQUEST", fields=["as_of"])
        date_from = date.fromordinal(as_of.toordinal() - days + 1)
        body = collect_pulse(connection, session.org_id, session.principal_id, circle, date_from, as_of,
                             after, limit)
    return {
        "circle": {"id": str(circle), "name": info.name, "timezone": info.timezone},
        "window": {"from": date_from.isoformat(), "to": as_of.isoformat(), "today": info.today.isoformat(),
                   "stale": as_of < info.today},
        **body,
    }
