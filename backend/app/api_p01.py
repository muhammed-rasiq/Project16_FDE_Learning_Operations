"""P01 API: administration, circles, project references and audit (all under /api/v1).

Every route resolves the caller's session first and then asks the scope service.
Writes go through run_command (idempotency + audit in one transaction) and carry
an expected version where they change an existing record.
"""
import uuid
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from app import scope
from app.commands import audit, audit_denied, check_version, run_command
from app.db import engine
from app.errors import ApiError
from app.identity import DEV_ISSUER, SessionContext, require_session

router = APIRouter(prefix="/api/v1", tags=["p01"])
ACTIVE = scope.ACTIVE

KEY = r"^[a-z0-9][a-z0-9-]{1,62}$"
SUBJECT = r"^[a-z0-9][a-z0-9._-]{0,127}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _admin(connection, request, session, action):
    try:
        scope.require_org_admin(connection, session)
    except ApiError:
        audit_denied(request, session, action)
        raise


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else value


# ---- membership views --------------------------------------------------------

MEMBERSHIP_SQL = """
    SELECT m.id, m.status, m.version, m.created_at, m.updated_at, m.principal_id,
           p.display_name, p.subject
    FROM membership m JOIN principal p ON p.id = m.principal_id
    WHERE m.org_id = :o
"""


def _membership_summary(row):
    return {"id": str(row.id), "display_name": row.display_name, "subject": row.subject, "status": row.status,
            "version": row.version, "created_at": _iso(row.created_at), "updated_at": _iso(row.updated_at)}


def _membership_detail(connection, org_id, membership_id):
    row = connection.execute(text(MEMBERSHIP_SQL + " AND m.id = :m"), {"o": org_id, "m": membership_id}).first()
    if row is None:
        raise ApiError(404, "NOT_FOUND")
    roles = connection.execute(text(f"""
        SELECT g.id, g.role, g.scope_type, g.scope_id, g.valid_from, g.version,
               COALESCE(c.name, pr.external_key || ' ' || pr.title) AS scope_label
        FROM role_grant g
        LEFT JOIN circle c ON c.org_id = g.org_id AND c.id = g.circle_id
        LEFT JOIN project_ref pr ON pr.org_id = g.org_id AND pr.id = g.project_ref_id
        WHERE g.org_id = :o AND g.principal_id = :p AND {ACTIVE.replace('valid_', 'g.valid_')}
        ORDER BY g.role, scope_label
    """), {"o": org_id, "p": row.principal_id}).all()
    circles = connection.execute(text("""
        SELECT c.id, c.key, c.name, cm.role, cm.joined_at FROM circle_member cm
        JOIN circle c ON c.org_id = cm.org_id AND c.id = cm.circle_id
        WHERE cm.org_id = :o AND cm.principal_id = :p AND cm.left_at IS NULL ORDER BY c.key
    """), {"o": org_id, "p": row.principal_id}).all()
    projects = connection.execute(text(f"""
        SELECT pr.id, pr.external_key, pr.title, pg.rights FROM project_grant pg
        JOIN project_ref pr ON pr.org_id = pg.org_id AND pr.id = pg.project_ref_id
        WHERE pg.org_id = :o AND pg.principal_id = :p AND {ACTIVE.replace('valid_', 'pg.valid_')}
        ORDER BY pr.external_key
    """), {"o": org_id, "p": row.principal_id}).all()
    return {
        **_membership_summary(row),
        "role_grants": [{"id": str(g.id), "role": g.role, "scope_type": g.scope_type, "scope_id": str(g.scope_id),
                         "scope_label": g.scope_label, "valid_from": _iso(g.valid_from), "version": g.version}
                        for g in roles],
        "circles": [{"id": str(c.id), "key": c.key, "name": c.name, "role": c.role, "joined_at": _iso(c.joined_at)}
                    for c in circles],
        "project_grants": [{"project_ref_id": str(p.id), "external_key": p.external_key, "title": p.title,
                            "rights": p.rights} for p in projects],
    }


# ---- /admin/invitations ------------------------------------------------------

class Invitation(Strict):
    subject: str = Field(pattern=SUBJECT)
    display_name: str = Field(min_length=1, max_length=120)


@router.get("/admin/invitations")
def list_invitations(request: Request, session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        _admin(connection, request, session, "admin.invitations.list")
        rows = connection.execute(text(MEMBERSHIP_SQL + " AND m.status = 'invited' ORDER BY m.created_at, m.id"),
                                  {"o": session.org_id}).all()
    return {"items": [_membership_summary(r) for r in rows]}


@router.post("/admin/invitations", status_code=201)
def create_invitation(body: Invitation, request: Request, session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        _admin(connection, request, session, "admin.invitations.create")

    def handler(connection):
        principal_id = connection.execute(text("""
            INSERT INTO principal(issuer, subject, display_name) VALUES (:i, :s, :n)
            ON CONFLICT (issuer, subject) DO UPDATE SET issuer = EXCLUDED.issuer RETURNING id
        """), {"i": DEV_ISSUER, "s": body.subject, "n": body.display_name}).scalar_one()
        membership_id = connection.execute(text("""
            INSERT INTO membership(org_id, principal_id, status, invited_by_principal_id)
            VALUES (:o, :p, 'invited', :by) RETURNING id
        """), {"o": session.org_id, "p": principal_id, "by": session.principal_id}).scalar_one()
        audit(connection, request, session, "membership.invite", "membership", membership_id, 1)
        return 201, _membership_detail(connection, session.org_id, membership_id)

    return run_command(request, session, body.model_dump(), handler)


# ---- /admin/memberships ------------------------------------------------------

class GrantSpec(Strict):
    role: Literal["org_admin", "facilitator", "mentor", "project_owner"]
    scope_id: uuid.UUID


class MembershipPatch(Strict):
    version: int = Field(gt=0)
    status: Optional[Literal["active", "suspended", "removed"]] = None
    add_role_grants: list[GrantSpec] = Field(default_factory=list, max_length=20)
    revoke_role_grant_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)


ROLE_SCOPE = {"org_admin": "organization", "facilitator": "circle", "mentor": "circle",
              "project_owner": "project"}
TRANSITIONS = {"invited": {"active", "removed"}, "active": {"suspended", "removed"},
               "suspended": {"active", "removed"}, "removed": set()}


@router.get("/admin/memberships")
def list_memberships(request: Request, session: SessionContext = Depends(require_session),
                     status: Optional[Literal["invited", "active", "suspended", "removed"]] = None):
    with engine.connect() as connection:
        _admin(connection, request, session, "admin.memberships.list")
        sql = MEMBERSHIP_SQL + (" AND m.status = :s" if status else "") + " ORDER BY p.display_name, m.id"
        rows = connection.execute(text(sql), {"o": session.org_id, "s": status}).all()
    return {"items": [_membership_summary(r) for r in rows]}


@router.get("/admin/memberships/{membership_id}")
def get_membership(membership_id: str, request: Request, session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        _admin(connection, request, session, "admin.memberships.read")
        return _membership_detail(connection, session.org_id, scope.parse_id(membership_id))


@router.patch("/admin/memberships/{membership_id}")
def patch_membership(membership_id: str, body: MembershipPatch, request: Request,
                     session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        _admin(connection, request, session, "admin.memberships.update")
    target = scope.parse_id(membership_id)
    if body.status is None and not body.add_role_grants and not body.revoke_role_grant_ids:
        raise ApiError(400, "NO_CHANGES")

    def handler(connection):
        row = connection.execute(text(
            "SELECT id, principal_id, status, version FROM membership WHERE org_id = :o AND id = :m FOR UPDATE"),
            {"o": session.org_id, "m": target}).first()
        if row is None:
            raise ApiError(404, "NOT_FOUND")
        check_version(body.version, row.version)
        status = row.status
        if body.status and body.status != status:
            if body.status not in TRANSITIONS[status]:
                raise ApiError(409, "INVALID_TRANSITION")
            connection.execute(text("UPDATE membership SET status = :s WHERE id = :m"), {"s": body.status, "m": target})
            audit(connection, request, session, "membership.status", "membership", target, row.version + 1,
                  details={"from": status, "to": body.status})
            status = body.status
            if status == "removed":
                _end_everything(connection, request, session, row.principal_id)

        for grant_id in body.revoke_role_grant_ids:
            revoked = connection.execute(text(f"""
                UPDATE role_grant SET valid_until = now(), version = version + 1, revoked_by_principal_id = :by
                WHERE org_id = :o AND id = :g AND principal_id = :p AND {ACTIVE}
                RETURNING role, scope_id, version
            """), {"o": session.org_id, "g": grant_id, "p": row.principal_id, "by": session.principal_id}).first()
            if revoked is None:
                raise ApiError(404, "NOT_FOUND")
            audit(connection, request, session, "role_grant.revoke", "role_grant", grant_id, revoked.version,
                  details={"role": revoked.role, "scope_id": revoked.scope_id, "membership_id": target})

        if body.add_role_grants and status != "active":
            raise ApiError(409, "MEMBERSHIP_NOT_ACTIVE")
        for spec in body.add_role_grants:
            scope_type = ROLE_SCOPE[spec.role]
            columns = {"organization": None, "circle": "circle_id", "project": "project_ref_id"}[scope_type]
            table = {"circle": "circle", "project": "project_ref"}.get(scope_type)
            if scope_type == "organization":
                if spec.scope_id != session.org_id:
                    raise ApiError(404, "NOT_FOUND")
            elif connection.execute(text(f"SELECT 1 FROM {table} WHERE org_id = :o AND id = :s"),
                                    {"o": session.org_id, "s": spec.scope_id}).first() is None:
                raise ApiError(404, "NOT_FOUND")
            extra_cols = f", {columns}" if columns else ""
            extra_vals = ", :s" if columns else ""
            grant_id = connection.execute(text(f"""
                INSERT INTO role_grant(org_id, principal_id, role, scope_type, scope_id, granted_by_principal_id
                                       {extra_cols})
                VALUES (:o, :p, :r, :t, :s, :by {extra_vals}) RETURNING id
            """), {"o": session.org_id, "p": row.principal_id, "r": spec.role, "t": scope_type,
                   "s": spec.scope_id, "by": session.principal_id}).scalar_one()
            audit(connection, request, session, "role_grant.grant", "role_grant", grant_id, 1,
                  details={"role": spec.role, "scope_id": spec.scope_id, "membership_id": target})

        _ensure_an_admin_remains(connection, session.org_id)
        connection.execute(text("UPDATE membership SET version = version + 1, updated_at = now() WHERE id = :m"),
                           {"m": target})
        return 200, _membership_detail(connection, session.org_id, target)

    return run_command(request, session, body.model_dump(mode="json") | {"membership_id": str(target)}, handler)


def _end_everything(connection, request, session, principal_id):
    """A removed member keeps no grants and leaves every circle (history is kept)."""
    params = {"o": session.org_id, "p": principal_id, "by": session.principal_id}
    connection.execute(text(f"UPDATE role_grant SET valid_until = now(), version = version + 1, "
                            f"revoked_by_principal_id = :by WHERE org_id = :o AND principal_id = :p AND {ACTIVE}"),
                       params)
    connection.execute(text(f"UPDATE project_grant SET valid_until = now(), version = version + 1, "
                            f"revoked_by_principal_id = :by WHERE org_id = :o AND principal_id = :p AND {ACTIVE}"),
                       params)
    connection.execute(text("UPDATE circle_member SET left_at = now(), version = version + 1 "
                            "WHERE org_id = :o AND principal_id = :p AND left_at IS NULL"), params)
    audit(connection, request, session, "membership.end_all_access", "principal", principal_id)


def _ensure_an_admin_remains(connection, org_id):
    remaining = connection.execute(text(f"""
        SELECT count(*) FROM role_grant g JOIN membership m ON m.org_id = g.org_id AND m.principal_id = g.principal_id
        WHERE g.org_id = :o AND g.role = 'org_admin' AND m.status = 'active' AND {ACTIVE.replace('valid_', 'g.valid_')}
    """), {"o": org_id}).scalar_one()
    if remaining == 0:
        raise ApiError(409, "LAST_ADMIN")


# ---- /circles ----------------------------------------------------------------

class Cadence(Strict):
    frequency: Literal["weekly", "fortnightly", "monthly"] = "weekly"
    weekday: int = Field(default=2, ge=0, le=6)
    local_time: str = Field(default="10:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class CircleCreate(Strict):
    key: str = Field(pattern=KEY)
    name: str = Field(min_length=1, max_length=120)
    timezone: str = Field(min_length=1, max_length=64)
    cadence: Cadence = Field(default_factory=Cadence)


def _circle_view(row, access=None, member_count=None):
    view = {"id": str(row.id), "key": row.key, "name": row.name, "timezone": row.timezone, "cadence": row.cadence,
            "cadence_version": row.cadence_version, "status": row.status, "version": row.version}
    if access:
        view["my_access"] = access
    if member_count is not None:
        view["member_count"] = member_count
    return view


@router.get("/circles")
def list_circles(session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        ids = scope.visible_circle_ids(connection, session.org_id, session.principal_id)
        rows = connection.execute(text("""
            SELECT c.*, (SELECT count(*) FROM circle_member cm
                          WHERE cm.org_id = c.org_id AND cm.circle_id = c.id AND cm.left_at IS NULL) AS members
            FROM circle c WHERE c.org_id = :o AND c.id = ANY(:ids) ORDER BY c.key
        """), {"o": session.org_id, "ids": ids}).all()
        return {"items": [_circle_view(r, scope.circle_access(connection, session.org_id, session.principal_id, r.id),
                                       r.members) for r in rows]}


@router.post("/circles", status_code=201)
def create_circle(body: CircleCreate, request: Request, session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        _admin(connection, request, session, "circles.create")
        if connection.execute(text("SELECT 1 FROM pg_timezone_names WHERE name = :t"),
                              {"t": body.timezone}).first() is None:
            raise ApiError(422, "INVALID_REQUEST", fields=["timezone"])

    def handler(connection):
        row = connection.execute(text("""
            INSERT INTO circle(org_id, key, name, timezone, cadence) VALUES (:o, :k, :n, :t, CAST(:c AS jsonb))
            RETURNING *
        """), {"o": session.org_id, "k": body.key, "n": body.name, "t": body.timezone,
               "c": body.cadence.model_dump_json()}).first()
        audit(connection, request, session, "circle.create", "circle", row.id, 1, details={"key": body.key})
        return 201, _circle_view(row, "manage", 0)

    return run_command(request, session, body.model_dump(), handler)


class CircleMemberAdd(Strict):
    membership_id: uuid.UUID
    role: Literal["learner", "facilitator", "mentor"] = "learner"
    transfer_from_circle_id: Optional[uuid.UUID] = None


def _roster(connection, org_id, circle_id, manager: bool):
    members = connection.execute(text("""
        SELECT cm.id, cm.role, cm.joined_at, cm.version, m.id AS membership_id, p.display_name
        FROM circle_member cm
        JOIN membership m ON m.org_id = cm.org_id AND m.principal_id = cm.principal_id
        JOIN principal p ON p.id = cm.principal_id
        WHERE cm.org_id = :o AND cm.circle_id = :c AND cm.left_at IS NULL ORDER BY p.display_name
    """), {"o": org_id, "c": circle_id}).all()
    leads = connection.execute(text(f"""
        SELECT g.role, p.display_name, g.valid_from FROM role_grant g JOIN principal p ON p.id = g.principal_id
        WHERE g.org_id = :o AND g.circle_id = :c AND g.role IN ('facilitator','mentor')
          AND {ACTIVE.replace('valid_', 'g.valid_')} ORDER BY g.role, p.display_name
    """), {"o": org_id, "c": circle_id}).all()
    items = []
    for m in members:
        item = {"display_name": m.display_name, "role": m.role, "joined_at": _iso(m.joined_at)}
        if manager:
            item |= {"circle_member_id": str(m.id), "membership_id": str(m.membership_id), "version": m.version}
        items.append(item)
    return {"items": items,
            "leads": [{"role": g.role, "display_name": g.display_name, "since": _iso(g.valid_from)} for g in leads]}


@router.get("/circles/{circle_id}/members")
def list_circle_members(circle_id: str, session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        cid, access = scope.require_circle(connection, session, circle_id)
        circle = connection.execute(text("SELECT * FROM circle WHERE org_id = :o AND id = :c"),
                                    {"o": session.org_id, "c": cid}).first()
        return {"circle": _circle_view(circle, access), **_roster(connection, session.org_id, cid, access == "manage")}


@router.post("/circles/{circle_id}/members", status_code=201)
def add_circle_member(circle_id: str, body: CircleMemberAdd, request: Request,
                      session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        try:
            cid, _ = scope.require_circle(connection, session, circle_id, manage=True)
        except ApiError as error:
            if error.status == 403:
                audit_denied(request, session, "circle.member_add")
            raise

    def handler(connection):
        member = connection.execute(text(
            "SELECT principal_id, status FROM membership WHERE org_id = :o AND id = :m"),
            {"o": session.org_id, "m": body.membership_id}).first()
        if member is None:
            raise ApiError(404, "NOT_FOUND")
        if member.status != "active":
            raise ApiError(409, "MEMBERSHIP_NOT_ACTIVE")
        details = {"membership_id": body.membership_id, "role": body.role}
        action = "circle.member_add"
        if body.transfer_from_circle_id:
            left = connection.execute(text("""
                UPDATE circle_member SET left_at = now(), version = version + 1
                WHERE org_id = :o AND circle_id = :from AND principal_id = :p AND left_at IS NULL RETURNING id
            """), {"o": session.org_id, "from": body.transfer_from_circle_id, "p": member.principal_id}).first()
            if left is None or body.transfer_from_circle_id == cid:
                raise ApiError(404, "NOT_FOUND")
            action, details["from_circle_id"] = "circle.member_transfer", body.transfer_from_circle_id
        new_id = connection.execute(text("""
            INSERT INTO circle_member(org_id, circle_id, principal_id, role) VALUES (:o, :c, :p, :r) RETURNING id
        """), {"o": session.org_id, "c": cid, "p": member.principal_id, "r": body.role}).scalar_one()
        audit(connection, request, session, action, "circle_member", new_id, 1, details=details | {"circle_id": cid})
        circle = connection.execute(text("SELECT * FROM circle WHERE id = :c"), {"c": cid}).first()
        return 201, {"circle": _circle_view(circle, "manage"), **_roster(connection, session.org_id, cid, True)}

    return run_command(request, session, body.model_dump(mode="json") | {"circle_id": str(cid)}, handler)


# ---- /project-references -----------------------------------------------------

class ProjectRefCreate(Strict):
    source_kind: Literal["synthetic", "manual"] = "manual"
    external_key: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    title: str = Field(min_length=1, max_length=200)
    classification: Literal["internal", "restricted", "confidential"] = "restricted"


class ProjectGrantSpec(Strict):
    membership_id: uuid.UUID
    rights: Literal["view", "contribute", "manage"] = "view"


class ProjectGrantsPut(Strict):
    version: int = Field(gt=0)
    grants: list[ProjectGrantSpec] = Field(max_length=200)

    @field_validator("grants")
    @classmethod
    def unique_members(cls, grants):
        if len({g.membership_id for g in grants}) != len(grants):
            raise ValueError("duplicate membership_id")
        return grants


def _project_grants(connection, org_id, ref_id):
    rows = connection.execute(text(f"""
        SELECT pg.id, pg.rights, pg.valid_from, m.id AS membership_id, p.display_name
        FROM project_grant pg
        JOIN membership m ON m.org_id = pg.org_id AND m.principal_id = pg.principal_id
        JOIN principal p ON p.id = pg.principal_id
        WHERE pg.org_id = :o AND pg.project_ref_id = :r AND {ACTIVE.replace('valid_', 'pg.valid_')}
        ORDER BY p.display_name
    """), {"o": org_id, "r": ref_id}).all()
    return [{"membership_id": str(r.membership_id), "display_name": r.display_name, "rights": r.rights,
             "since": _iso(r.valid_from)} for r in rows]


def _project_view(connection, row, access):
    view = {"id": str(row.id), "source_kind": row.source_kind, "external_key": row.external_key,
            "title": row.title, "classification": row.classification, "my_access": access}
    if access == "manage":
        view |= {"version": row.version, "grants": _project_grants(connection, row.org_id, row.id)}
    return view


@router.get("/project-references")
def list_project_references(session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        visible = scope.visible_project_ids(connection, session.org_id, session.principal_id)
        rows = connection.execute(text(
            "SELECT * FROM project_ref WHERE org_id = :o AND id = ANY(:ids) ORDER BY external_key, source_kind"),
            {"o": session.org_id, "ids": list(visible)}).all()
        return {"items": [_project_view(connection, r, visible[r.id]) for r in rows]}


@router.post("/project-references", status_code=201)
def create_project_reference(body: ProjectRefCreate, request: Request,
                             session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        _admin(connection, request, session, "project_ref.create")

    def handler(connection):
        row = connection.execute(text("""
            INSERT INTO project_ref(org_id, source_kind, external_key, title, classification)
            VALUES (:o, :sk, :k, :t, :c) RETURNING *
        """), {"o": session.org_id, "sk": body.source_kind, "k": body.external_key, "t": body.title,
               "c": body.classification}).first()
        audit(connection, request, session, "project_ref.create", "project_ref", row.id, 1,
              details={"external_key": body.external_key, "classification": body.classification})
        return 201, _project_view(connection, row, "manage")

    return run_command(request, session, body.model_dump(), handler)


@router.put("/project-references/{ref_id}/grants")
def put_project_grants(ref_id: str, body: ProjectGrantsPut, request: Request,
                       session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        try:
            rid, _ = scope.require_project(connection, session, ref_id, manage=True)
        except ApiError as error:
            if error.status == 403:
                audit_denied(request, session, "project_grant.replace")
            raise

    def handler(connection):
        ref = connection.execute(text("SELECT * FROM project_ref WHERE org_id = :o AND id = :r FOR UPDATE"),
                                 {"o": session.org_id, "r": rid}).first()
        check_version(body.version, ref.version)
        wanted = {}
        for spec in body.grants:
            member = connection.execute(text("SELECT principal_id, status FROM membership WHERE org_id = :o AND id = :m"),
                                        {"o": session.org_id, "m": spec.membership_id}).first()
            if member is None:
                raise ApiError(404, "NOT_FOUND")
            if member.status != "active":
                raise ApiError(409, "MEMBERSHIP_NOT_ACTIVE")
            wanted[member.principal_id] = (spec.rights, spec.membership_id)
        current = {r.principal_id: (r.id, r.rights) for r in connection.execute(text(
            f"SELECT id, principal_id, rights FROM project_grant WHERE org_id = :o AND project_ref_id = :r AND {ACTIVE}"),
            {"o": session.org_id, "r": rid})}
        changed = False
        for principal_id, (grant_id, rights) in current.items():
            if wanted.get(principal_id, (None,))[0] != rights:
                connection.execute(text("UPDATE project_grant SET valid_until = now(), version = version + 1, "
                                        "revoked_by_principal_id = :by WHERE id = :g"),
                                   {"g": grant_id, "by": session.principal_id})
                audit(connection, request, session, "project_grant.revoke", "project_grant", grant_id,
                      details={"project_ref_id": rid, "rights": rights})
                changed = True
        for principal_id, (rights, membership_id) in wanted.items():
            if current.get(principal_id, (None, None))[1] != rights:
                grant_id = connection.execute(text("""
                    INSERT INTO project_grant(org_id, project_ref_id, principal_id, rights, granted_by_principal_id)
                    VALUES (:o, :r, :p, :rights, :by) RETURNING id
                """), {"o": session.org_id, "r": rid, "p": principal_id, "rights": rights,
                       "by": session.principal_id}).scalar_one()
                audit(connection, request, session, "project_grant.grant", "project_grant", grant_id, 1,
                      details={"project_ref_id": rid, "membership_id": membership_id, "rights": rights})
                changed = True
        if changed:
            connection.execute(text("UPDATE project_ref SET version = version + 1, updated_at = now() WHERE id = :r"),
                               {"r": rid})
        ref = connection.execute(text("SELECT * FROM project_ref WHERE id = :r"), {"r": rid}).first()
        return 200, _project_view(connection, ref, "manage")

    return run_command(request, session, body.model_dump(mode="json") | {"ref_id": str(rid)}, handler)


# ---- /audit ------------------------------------------------------------------

@router.get("/audit")
def list_audit(request: Request, session: SessionContext = Depends(require_session),
               limit: int = Query(50, ge=1, le=200), before: Optional[datetime] = None):
    with engine.connect() as connection:
        _admin(connection, request, session, "audit.read")
        rows = connection.execute(text("""
            SELECT a.id, a.action, a.target_type, a.target_id, a.target_version, a.result, a.correlation_id,
                   a.details, a.created_at, p.display_name AS actor
            FROM audit_event a LEFT JOIN principal p ON p.id = a.actor_principal_id
            WHERE a.org_id = :o AND (CAST(:before AS timestamptz) IS NULL OR a.created_at < CAST(:before AS timestamptz))
            ORDER BY a.created_at DESC, a.id DESC LIMIT :limit
        """), {"o": session.org_id, "before": before, "limit": limit}).all()
    items = [{"id": str(r.id), "action": r.action, "target_type": r.target_type,
              "target_id": str(r.target_id) if r.target_id else None, "target_version": r.target_version,
              "result": r.result, "actor": r.actor, "correlation_id": str(r.correlation_id), "details": r.details,
              "created_at": _iso(r.created_at)} for r in rows]
    return {"items": items, "next_before": items[-1]["created_at"] if len(items) == limit else None}
