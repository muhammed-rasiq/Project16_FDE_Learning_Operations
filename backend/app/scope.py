"""Deny-by-default scope service (P01, extended additively in P02).

Every check takes the caller's organization and principal and reads the
*current* grants from the database, so a revoked grant stops access on the next
request. The functions take a connection and plain ids (not an HTTP request),
so the worker can use the same rules when it gains P01 jobs.

Rules:
- Nothing is visible unless a rule below grants it, and only inside the caller's organization.
- A resource outside the caller's scope is reported as 404 NOT_FOUND, identical to a resource
  that does not exist, so existence, titles and counts never leak.
- A visible resource the caller may not change gives 403 FORBIDDEN.
- Circle membership never grants project access; project grants never grant circle access;
  no P01 rule grants coaching access.
"""
import uuid

from sqlalchemy import text

from app.errors import ApiError

ACTIVE = "valid_from <= now() AND (valid_until IS NULL OR valid_until > now())"


def parse_id(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(raw))
    except ValueError:
        raise ApiError(404, "NOT_FOUND") from None


def has_role(connection, org_id, principal_id, role, scope_id=None) -> bool:
    sql = (f"SELECT 1 FROM role_grant WHERE org_id = :o AND principal_id = :p AND role = :r AND {ACTIVE}"
           + (" AND scope_id = :s" if scope_id is not None else "") + " LIMIT 1")
    params = {"o": org_id, "p": principal_id, "r": role, "s": scope_id}
    return connection.execute(text(sql), params).first() is not None


def is_org_admin(connection, org_id, principal_id) -> bool:
    return has_role(connection, org_id, principal_id, "org_admin", org_id)


def require_org_admin(connection, session) -> None:
    if not is_org_admin(connection, session.org_id, session.principal_id):
        raise ApiError(403, "FORBIDDEN")


# ---- circles ---------------------------------------------------------------

def circle_access(connection, org_id, principal_id, circle_id):
    """Return 'manage', 'facilitator', 'mentor', 'member' or None."""
    exists = connection.execute(text("SELECT 1 FROM circle WHERE org_id = :o AND id = :c"),
                                {"o": org_id, "c": circle_id}).first()
    if exists is None:
        return None
    if is_org_admin(connection, org_id, principal_id):
        return "manage"
    for role in ("facilitator", "mentor"):
        if has_role(connection, org_id, principal_id, role, circle_id):
            return role
    member = connection.execute(text(
        "SELECT 1 FROM circle_member WHERE org_id = :o AND circle_id = :c AND principal_id = :p AND left_at IS NULL"
    ), {"o": org_id, "c": circle_id, "p": principal_id}).first()
    return "member" if member else None


def require_circle(connection, session, raw_id, manage=False) -> tuple[uuid.UUID, str]:
    circle_id = parse_id(raw_id)
    access = circle_access(connection, session.org_id, session.principal_id, circle_id)
    if access is None:
        raise ApiError(404, "NOT_FOUND")
    if manage and access != "manage":
        raise ApiError(403, "FORBIDDEN")
    return circle_id, access


def visible_circle_ids(connection, org_id, principal_id) -> list[uuid.UUID]:
    if is_org_admin(connection, org_id, principal_id):
        rows = connection.execute(text("SELECT id FROM circle WHERE org_id = :o"), {"o": org_id})
    else:
        rows = connection.execute(text(f"""
            SELECT circle_id AS id FROM circle_member
             WHERE org_id = :o AND principal_id = :p AND left_at IS NULL
            UNION
            SELECT circle_id FROM role_grant
             WHERE org_id = :o AND principal_id = :p AND role IN ('facilitator','mentor') AND {ACTIVE}
        """), {"o": org_id, "p": principal_id})
    return [row.id for row in rows]


# ---- project references ----------------------------------------------------

def project_access(connection, org_id, principal_id, ref_id):
    """Return 'manage' (admin or project owner), the granted rights ('view'/'contribute'/'manage'), or None."""
    exists = connection.execute(text("SELECT 1 FROM project_ref WHERE org_id = :o AND id = :r"),
                                {"o": org_id, "r": ref_id}).first()
    if exists is None:
        return None
    if is_org_admin(connection, org_id, principal_id) or has_role(connection, org_id, principal_id,
                                                                  "project_owner", ref_id):
        return "manage"
    rights = connection.execute(text(f"""
        SELECT rights FROM project_grant
         WHERE org_id = :o AND project_ref_id = :r AND principal_id = :p AND {ACTIVE}
    """), {"o": org_id, "r": ref_id, "p": principal_id}).scalar_one_or_none()
    return rights


def require_project(connection, session, raw_id, manage=False) -> tuple[uuid.UUID, str]:
    ref_id = parse_id(raw_id)
    access = project_access(connection, session.org_id, session.principal_id, ref_id)
    if access is None:
        raise ApiError(404, "NOT_FOUND")
    if manage and access != "manage":
        raise ApiError(403, "FORBIDDEN")
    return ref_id, access


def visible_project_ids(connection, org_id, principal_id) -> dict[uuid.UUID, str]:
    """Map of visible project_ref id -> caller's access level."""
    if is_org_admin(connection, org_id, principal_id):
        rows = connection.execute(text("SELECT id FROM project_ref WHERE org_id = :o"), {"o": org_id})
        return {row.id: "manage" for row in rows}
    visible = {row.project_ref_id: row.rights for row in connection.execute(text(f"""
        SELECT project_ref_id, rights FROM project_grant WHERE org_id = :o AND principal_id = :p AND {ACTIVE}
    """), {"o": org_id, "p": principal_id})}
    for row in connection.execute(text(f"""
        SELECT project_ref_id FROM role_grant
         WHERE org_id = :o AND principal_id = :p AND role = 'project_owner' AND {ACTIVE}
    """), {"o": org_id, "p": principal_id}):
        visible[row.project_ref_id] = "manage"
    return visible


# ---- P02: circle participation -------------------------------------------------

def circle_participation(connection, org_id, principal_id, circle_id):
    """Return 'facilitator', 'mentor', 'member' or None.

    Unlike circle_access, organization administration is NOT participation: an org admin
    without a circle role neither posts check-ins in, nor reads the contributions of, that circle.
    """
    for role in ("facilitator", "mentor"):
        if has_role(connection, org_id, principal_id, role, circle_id):
            return role
    member = connection.execute(text(
        "SELECT 1 FROM circle_member WHERE org_id = :o AND circle_id = :c AND principal_id = :p AND left_at IS NULL"
    ), {"o": org_id, "c": circle_id, "p": principal_id}).first()
    return "member" if member else None
