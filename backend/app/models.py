"""SQLAlchemy 2 models for P01 (0002_p01_org_scope), P02 (0003_p02_checkins) and P03 (0004_p03_sessions).

The migration is the source of truth for the schema; tests compare these models
against the migrated database so the two cannot drift silently.
"""
import uuid
from datetime import date, datetime

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
                        PrimaryKeyConstraint, Text, UniqueConstraint, text)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NOW = text("now()")
NEW_UUID = text("gen_random_uuid()")


class Base(DeclarativeBase):
    pass


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, server_default=NEW_UUID)


def _org_fk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("organization.id", ondelete="RESTRICT"))


def _principal_fk(nullable: bool = True):
    return mapped_column(UUID(as_uuid=True), ForeignKey("principal.id", ondelete="RESTRICT"), nullable=nullable)


def _version() -> Mapped[int]:
    return mapped_column(Integer, server_default=text("1"))


class Organization(Base):
    __tablename__ = "organization"
    __table_args__ = (
        UniqueConstraint("key", name="uq_organization_key"),
        CheckConstraint("key ~ '^[a-z0-9][a-z0-9-]{1,62}$'", name="ck_organization_key"),
    )
    id: Mapped[uuid.UUID] = _pk()
    key: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)


class Principal(Base):
    __tablename__ = "principal"
    __table_args__ = (
        UniqueConstraint("issuer", "subject", name="uq_principal_issuer_subject"),
        CheckConstraint("issuer <> '' AND subject <> ''", name="ck_principal_identity"),
    )
    id: Mapped[uuid.UUID] = _pk()
    issuer: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)


class Membership(Base):
    __tablename__ = "membership"
    __table_args__ = (
        UniqueConstraint("org_id", "principal_id", name="uq_membership_org_principal"),
        UniqueConstraint("org_id", "id", name="uq_membership_org_id"),
        CheckConstraint("status IN ('invited','active','suspended','removed')", name="ck_membership_status"),
        CheckConstraint("version > 0", name="ck_membership_version"),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    principal_id: Mapped[uuid.UUID] = _principal_fk(nullable=False)
    status: Mapped[str] = mapped_column(Text, server_default=text("'invited'"))
    version: Mapped[int] = _version()
    invited_by_principal_id: Mapped[uuid.UUID | None] = _principal_fk()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)


class Circle(Base):
    __tablename__ = "circle"
    __table_args__ = (
        UniqueConstraint("org_id", "key", name="uq_circle_org_key"),
        UniqueConstraint("org_id", "id", name="uq_circle_org_id"),
        CheckConstraint("timezone <> ''", name="ck_circle_timezone"),
        CheckConstraint("status IN ('active','archived')", name="ck_circle_status"),
        CheckConstraint("cadence_version > 0 AND version > 0", name="ck_circle_versions"),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    key: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text)
    cadence: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    cadence_version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    version: Mapped[int] = _version()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)


class ProjectRef(Base):
    __tablename__ = "project_ref"
    __table_args__ = (
        UniqueConstraint("org_id", "source_kind", "external_key", name="uq_project_ref_org_source_key"),
        UniqueConstraint("org_id", "id", name="uq_project_ref_org_id"),
        CheckConstraint("source_kind IN ('synthetic','manual')", name="ck_project_ref_source_kind"),
        CheckConstraint("external_key <> ''", name="ck_project_ref_external_key"),
        CheckConstraint("classification IN ('internal','restricted','confidential')",
                        name="ck_project_ref_classification"),
        CheckConstraint("version > 0", name="ck_project_ref_version"),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    source_kind: Mapped[str] = mapped_column(Text)
    external_key: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    classification: Mapped[str] = mapped_column(Text, server_default=text("'restricted'"))
    version: Mapped[int] = _version()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)


class CircleMember(Base):
    __tablename__ = "circle_member"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_circle_member_org_id"),
        ForeignKeyConstraint(["org_id", "circle_id"], ["circle.org_id", "circle.id"],
                             name="fk_circle_member_circle", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "principal_id"], ["membership.org_id", "membership.principal_id"],
                             name="fk_circle_member_membership", ondelete="RESTRICT"),
        CheckConstraint("role IN ('learner','facilitator','mentor')", name="ck_circle_member_role"),
        CheckConstraint("left_at IS NULL OR left_at >= joined_at", name="ck_circle_member_period"),
        CheckConstraint("version > 0", name="ck_circle_member_version"),
        Index("uq_circle_member_active", "circle_id", "principal_id", unique=True,
              postgresql_where=text("left_at IS NULL")),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    circle_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    principal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    role: Mapped[str] = mapped_column(Text, server_default=text("'learner'"))
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = _version()


class RoleGrant(Base):
    __tablename__ = "role_grant"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "principal_id"], ["membership.org_id", "membership.principal_id"],
                             name="fk_role_grant_membership", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "circle_id"], ["circle.org_id", "circle.id"],
                             name="fk_role_grant_circle", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "project_ref_id"], ["project_ref.org_id", "project_ref.id"],
                             name="fk_role_grant_project_ref", ondelete="RESTRICT"),
        CheckConstraint(
            "(scope_type = 'organization' AND scope_id = org_id AND circle_id IS NULL AND project_ref_id IS NULL)"
            " OR (scope_type = 'circle' AND circle_id IS NOT NULL AND scope_id = circle_id"
            " AND project_ref_id IS NULL)"
            " OR (scope_type = 'project' AND project_ref_id IS NOT NULL AND scope_id = project_ref_id"
            " AND circle_id IS NULL)",
            name="ck_role_grant_scope"),
        CheckConstraint(
            "(role = 'org_admin' AND scope_type = 'organization')"
            " OR (role IN ('facilitator','mentor') AND scope_type = 'circle')"
            " OR (role = 'project_owner' AND scope_type = 'project')",
            name="ck_role_grant_role_scope"),
        CheckConstraint("valid_until IS NULL OR valid_until >= valid_from", name="ck_role_grant_period"),
        CheckConstraint("version > 0", name="ck_role_grant_version"),
        Index("uq_role_grant_active", "org_id", "principal_id", "role", "scope_type", "scope_id", unique=True,
              postgresql_where=text("valid_until IS NULL")),
        Index("ix_role_grant_principal_active", "org_id", "principal_id",
              postgresql_where=text("valid_until IS NULL")),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    principal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    role: Mapped[str] = mapped_column(Text)
    scope_type: Mapped[str] = mapped_column(Text)
    scope_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    circle_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    project_ref_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = _version()
    granted_by_principal_id: Mapped[uuid.UUID | None] = _principal_fk()
    revoked_by_principal_id: Mapped[uuid.UUID | None] = _principal_fk()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)


class ProjectGrant(Base):
    __tablename__ = "project_grant"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "project_ref_id"], ["project_ref.org_id", "project_ref.id"],
                             name="fk_project_grant_project_ref", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "principal_id"], ["membership.org_id", "membership.principal_id"],
                             name="fk_project_grant_membership", ondelete="RESTRICT"),
        CheckConstraint("rights IN ('view','contribute','manage')", name="ck_project_grant_rights"),
        CheckConstraint("valid_until IS NULL OR valid_until >= valid_from", name="ck_project_grant_period"),
        CheckConstraint("version > 0", name="ck_project_grant_version"),
        Index("uq_project_grant_active", "project_ref_id", "principal_id", unique=True,
              postgresql_where=text("valid_until IS NULL")),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    project_ref_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    principal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    rights: Mapped[str] = mapped_column(Text, server_default=text("'view'"))
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = _version()
    granted_by_principal_id: Mapped[uuid.UUID | None] = _principal_fk()
    revoked_by_principal_id: Mapped[uuid.UUID | None] = _principal_fk()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)


class AuditEvent(Base):
    __tablename__ = "audit_event"
    __table_args__ = (
        CheckConstraint("result IN ('success','denied','conflict','invalid')", name="ck_audit_event_result"),
        Index("ix_audit_event_org_created", "org_id", "created_at", "id"),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    actor_principal_id: Mapped[uuid.UUID | None] = _principal_fk()
    action: Mapped[str] = mapped_column(Text)
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    target_version: Mapped[int | None] = mapped_column(Integer)
    result: Mapped[str] = mapped_column(Text)
    correlation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    details: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_record"
    __table_args__ = (
        PrimaryKeyConstraint("org_id", "principal_id", "idempotency_key", name="pk_idempotency_record"),
        ForeignKeyConstraint(["org_id", "principal_id"], ["membership.org_id", "membership.principal_id"],
                             name="fk_idempotency_record_membership", ondelete="RESTRICT"),
        CheckConstraint("length(idempotency_key) BETWEEN 8 AND 128", name="ck_idempotency_key_length"),
    )
    org_id: Mapped[uuid.UUID] = _org_fk()
    principal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    idempotency_key: Mapped[str] = mapped_column(Text)
    request_hash: Mapped[str] = mapped_column(Text)
    response_status: Mapped[int] = mapped_column(Integer)
    response_body: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)


class AppSession(Base):
    __tablename__ = "app_session"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_app_session_token_hash"),
        CheckConstraint("expires_at > created_at", name="ck_app_session_expiry"),
    )
    id: Mapped[uuid.UUID] = _pk()
    token_hash: Mapped[str] = mapped_column(Text)
    csrf_hash: Mapped[str] = mapped_column(Text)
    principal_id: Mapped[uuid.UUID] = _principal_fk(nullable=False)
    active_org_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---- P02 (migration 0003_p02_checkins) ----------------------------------------

INTENT_VALUES = "('learning','achievement','help','discussion','experience')"


class Checkin(Base):
    __tablename__ = "checkin"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_checkin_org_id"),
        ForeignKeyConstraint(["org_id", "circle_id"], ["circle.org_id", "circle.id"],
                             name="fk_checkin_circle", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "project_ref_id"], ["project_ref.org_id", "project_ref.id"],
                             name="fk_checkin_project_ref", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "author_principal_id"], ["membership.org_id", "membership.principal_id"],
                             name="fk_checkin_author_membership", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "id", "latest_revision_id"],
                             ["checkin_revision.org_id", "checkin_revision.checkin_id", "checkin_revision.id"],
                             name="fk_checkin_latest_revision", ondelete="RESTRICT", use_alter=True),
        CheckConstraint("status IN ('draft','submitted','corrected','withdrawn')", name="ck_checkin_status"),
        CheckConstraint("(status = 'withdrawn') = (withdrawn_at IS NOT NULL)", name="ck_checkin_withdrawn"),
        CheckConstraint("version > 0", name="ck_checkin_version"),
        Index("uq_checkin_live_project", "org_id", "circle_id", "author_principal_id", "window_key", "project_ref_id",
              unique=True, postgresql_where=text("status <> 'withdrawn' AND project_ref_id IS NOT NULL")),
        Index("uq_checkin_live_general", "org_id", "circle_id", "author_principal_id", "window_key",
              unique=True, postgresql_where=text("status <> 'withdrawn' AND project_ref_id IS NULL")),
        Index("ix_checkin_circle_window", "org_id", "circle_id", "window_key"),
        Index("ix_checkin_author_updated", "org_id", "author_principal_id", "updated_at", "id"),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    circle_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    project_ref_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    author_principal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    window_key: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"))
    latest_revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    version: Mapped[int] = _version()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CheckinRevision(Base):
    __tablename__ = "checkin_revision"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_checkin_revision_org_id"),
        UniqueConstraint("checkin_id", "revision_number", name="uq_checkin_revision_number"),
        UniqueConstraint("previous_revision_id", name="uq_checkin_revision_previous"),
        UniqueConstraint("org_id", "checkin_id", "id", name="uq_checkin_revision_checkin_id"),
        ForeignKeyConstraint(["org_id", "checkin_id"], ["checkin.org_id", "checkin.id"],
                             name="fk_checkin_revision_checkin", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "checkin_id", "previous_revision_id"],
                             ["checkin_revision.org_id", "checkin_revision.checkin_id", "checkin_revision.id"],
                             name="fk_checkin_revision_previous"),  # NO ACTION: checked per statement
        CheckConstraint("summary ~ '[^[:space:]]' AND char_length(summary) <= 280", name="ck_checkin_revision_summary"),
        CheckConstraint("detail IS NULL OR char_length(detail) <= 4000", name="ck_checkin_revision_detail"),
        CheckConstraint(f"intent IS NULL OR intent IN {INTENT_VALUES}", name="ck_checkin_revision_intent"),
        CheckConstraint("visibility IN ('circle','private')", name="ck_checkin_revision_visibility"),
        CheckConstraint("(revision_number = 1) = (previous_revision_id IS NULL)", name="ck_checkin_revision_chain"),
        CheckConstraint("revision_number > 0", name="ck_checkin_revision_number"),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    checkin_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    previous_revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    revision_number: Mapped[int] = mapped_column(Integer)
    summary: Mapped[str] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text)
    intent: Mapped[str | None] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(Text, server_default=text("'circle'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScopedEvidenceRef(Base):
    __tablename__ = "scoped_evidence_ref"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "revision_id"], ["checkin_revision.org_id", "checkin_revision.id"],
                             name="fk_scoped_evidence_ref_revision", ondelete="RESTRICT"),
        CheckConstraint("type IN ('repository_link')", name="ck_scoped_evidence_ref_type"),
        CheckConstraint("opaque_reference ~ '^https://[^\\s@/]+(/[^\\s]*)?$' AND char_length(opaque_reference) <= 2048",
                        name="ck_scoped_evidence_ref_link"),
        CheckConstraint("classification IN ('internal','restricted','confidential')",
                        name="ck_scoped_evidence_ref_classification"),
        Index("ix_scoped_evidence_ref_revision", "org_id", "revision_id"),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    revision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    type: Mapped[str] = mapped_column(Text, server_default=text("'repository_link'"))
    opaque_reference: Mapped[str] = mapped_column(Text)
    classification: Mapped[str] = mapped_column(Text, server_default=text("'restricted'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=NOW)


# ---- P03 (migration 0004_p03_sessions) ------------------------------------------


def _member(column, name):
    return ForeignKeyConstraint(["org_id", column], ["membership.org_id", "membership.principal_id"],
                                name=name, ondelete="RESTRICT")


def _uuid(nullable: bool = False):
    return mapped_column(UUID(as_uuid=True), nullable=nullable)


def _when(nullable: bool = False):
    return mapped_column(DateTime(timezone=True), nullable=nullable, server_default=None if nullable else NOW)


class Session(Base):
    __tablename__ = "session"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_session_org_id"),
        ForeignKeyConstraint(["org_id", "circle_id"], ["circle.org_id", "circle.id"],
                             name="fk_session_circle", ondelete="RESTRICT"),
        _member("created_by", "fk_session_created_by"),
        CheckConstraint("mode IN ('live','hybrid','async')", name="ck_session_mode"),
        CheckConstraint("state IN ('planned','open','closed','published','cancelled')", name="ck_session_state"),
        CheckConstraint("char_length(timezone) BETWEEN 1 AND 64", name="ck_session_timezone"),
        CheckConstraint("cadence_version > 0 AND version > 0", name="ck_session_versions"),
        CheckConstraint("duration_minutes BETWEEN 5 AND 480", name="ck_session_duration"),
        CheckConstraint("(state = 'cancelled') = (cancel_reason IS NOT NULL AND cancelled_at IS NOT NULL)",
                        name="ck_session_cancellation"),
        CheckConstraint("cancel_reason IS NULL OR cancel_reason ~ '[^[:space:]]' "
                           "AND char_length(cancel_reason) <= 500",
                        name="ck_session_cancel_reason"),
        CheckConstraint("(state IN ('closed','published')) <= (opened_at IS NOT NULL AND closed_at IS NOT NULL)",
                        name="ck_session_closed_times"),
        CheckConstraint("(state = 'published') = (published_at IS NOT NULL)", name="ck_session_published"),
        Index("uq_session_circle_start", "org_id", "circle_id", "starts_at", unique=True,
              postgresql_where=text("state <> 'cancelled'")),
        Index("ix_session_circle_starts", "org_id", "circle_id", "starts_at", "id"),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    circle_id: Mapped[uuid.UUID] = _uuid()
    mode: Mapped[str] = mapped_column(Text)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str] = mapped_column(Text)
    cadence_version: Mapped[int] = mapped_column(Integer)
    duration_minutes: Mapped[int] = mapped_column(Integer, server_default=text("60"))
    state: Mapped[str] = mapped_column(Text, server_default=text("'planned'"))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = _uuid()
    version: Mapped[int] = _version()
    created_at: Mapped[datetime] = _when()
    opened_at: Mapped[datetime | None] = _when(True)
    closed_at: Mapped[datetime | None] = _when(True)
    published_at: Mapped[datetime | None] = _when(True)
    cancelled_at: Mapped[datetime | None] = _when(True)


class FollowupItem(Base):
    __tablename__ = "followup_item"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_followup_item_org_id"),
        ForeignKeyConstraint(["org_id", "session_id"], ["session.org_id", "session.id"],
                             name="fk_followup_item_session", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "session_id", "agenda_item_id"],
                             ["agenda_item.org_id", "agenda_item.session_id", "agenda_item.id"],
                             name="fk_followup_item_agenda_item", ondelete="RESTRICT", use_alter=True),
        _member("owner_principal_id", "fk_followup_item_owner"),
        _member("created_by", "fk_followup_item_created_by"),
        CheckConstraint("title ~ '[^[:space:]]' AND char_length(title) <= 280", name="ck_followup_item_title"),
        CheckConstraint("state IN ('open','done','dropped')", name="ck_followup_item_state"),
        CheckConstraint("(state = 'open') = (closed_at IS NULL)", name="ck_followup_item_closed"),
        CheckConstraint("version > 0", name="ck_followup_item_version"),
        Index("ix_followup_item_owner", "org_id", "owner_principal_id", "state"),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    session_id: Mapped[uuid.UUID] = _uuid()
    agenda_item_id: Mapped[uuid.UUID | None] = _uuid(True)
    owner_principal_id: Mapped[uuid.UUID] = _uuid()
    title: Mapped[str] = mapped_column(Text)
    due_on: Mapped[date | None] = mapped_column(Date)
    state: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    created_by: Mapped[uuid.UUID] = _uuid()
    version: Mapped[int] = _version()
    created_at: Mapped[datetime] = _when()
    closed_at: Mapped[datetime | None] = _when(True)


class AgendaItem(Base):
    __tablename__ = "agenda_item"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_agenda_item_org_id"),
        UniqueConstraint("org_id", "session_id", "id", name="uq_agenda_item_session_id"),
        UniqueConstraint("session_id", "position", name="uq_agenda_item_position",
                         deferrable=True, initially="DEFERRED"),
        ForeignKeyConstraint(["org_id", "session_id"], ["session.org_id", "session.id"],
                             name="fk_agenda_item_session", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "source_checkin_id", "source_revision_id"],
                             ["checkin_revision.org_id", "checkin_revision.checkin_id", "checkin_revision.id"],
                             name="fk_agenda_item_source_revision", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "carried_followup_id"], ["followup_item.org_id", "followup_item.id"],
                             name="fk_agenda_item_carried_followup", ondelete="RESTRICT"),
        _member("added_by", "fk_agenda_item_added_by"),
        CheckConstraint("origin IN ('async','live','carried')", name="ck_agenda_item_origin"),
        CheckConstraint(
            "(origin = 'async') = (source_checkin_id IS NOT NULL AND source_revision_id IS NOT NULL) "
            "AND (origin = 'carried') = (carried_followup_id IS NOT NULL) "
            "AND (origin <> 'live' OR topic IS NOT NULL)", name="ck_agenda_item_source"),
        CheckConstraint("topic IS NULL OR topic ~ '[^[:space:]]' AND char_length(topic) <= 280",
                        name="ck_agenda_item_topic"),
        CheckConstraint("decision IS NULL OR char_length(decision) <= 4000", name="ck_agenda_item_decision"),
        CheckConstraint("status IN ('queued','discussing','discussed','parked')", name="ck_agenda_item_status"),
        CheckConstraint("timebox_minutes IS NULL OR timebox_minutes BETWEEN 1 AND 240",
                        name="ck_agenda_item_timebox"),
        CheckConstraint("position > 0 AND version > 0", name="ck_agenda_item_numbers"),
        Index("uq_agenda_item_source", "session_id", "source_checkin_id", unique=True,
              postgresql_where=text("source_checkin_id IS NOT NULL")),
        Index("uq_agenda_item_carried", "session_id", "carried_followup_id", unique=True,
              postgresql_where=text("carried_followup_id IS NOT NULL")),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    session_id: Mapped[uuid.UUID] = _uuid()
    position: Mapped[int] = mapped_column(Integer)
    origin: Mapped[str] = mapped_column(Text)
    source_checkin_id: Mapped[uuid.UUID | None] = _uuid(True)
    source_revision_id: Mapped[uuid.UUID | None] = _uuid(True)
    carried_followup_id: Mapped[uuid.UUID | None] = _uuid(True)
    topic: Mapped[str | None] = mapped_column(Text)
    decision: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'queued'"))
    early: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    timebox_minutes: Mapped[int | None] = mapped_column(Integer)
    added_by: Mapped[uuid.UUID] = _uuid()
    version: Mapped[int] = _version()
    created_at: Mapped[datetime] = _when()
    updated_at: Mapped[datetime] = _when()


class RecapRevision(Base):
    __tablename__ = "recap_revision"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_recap_revision_org_id"),
        UniqueConstraint("org_id", "session_id", "id", name="uq_recap_revision_session_id"),
        UniqueConstraint("session_id", "content_version", name="uq_recap_revision_version"),
        UniqueConstraint("supersedes_id", name="uq_recap_revision_supersedes"),
        ForeignKeyConstraint(["org_id", "session_id"], ["session.org_id", "session.id"],
                             name="fk_recap_revision_session", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "session_id", "supersedes_id"],
                             ["recap_revision.org_id", "recap_revision.session_id", "recap_revision.id"],
                             name="fk_recap_revision_supersedes"),
        _member("created_by", "fk_recap_revision_created_by"),
        CheckConstraint("content ~ '[^[:space:]]' AND char_length(content) <= 8000", name="ck_recap_revision_content"),
        CheckConstraint("visibility IN ('circle','facilitators')", name="ck_recap_revision_visibility"),
        CheckConstraint("(content_version = 1) = (supersedes_id IS NULL) "
                        "AND (supersedes_id IS NULL) = (correction_reason IS NULL)", name="ck_recap_revision_chain"),
        CheckConstraint("correction_reason IS NULL OR correction_reason ~ '[^[:space:]]' "
                        "AND char_length(correction_reason) <= 500", name="ck_recap_revision_reason"),
        CheckConstraint("content_version > 0", name="ck_recap_revision_number"),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    session_id: Mapped[uuid.UUID] = _uuid()
    content_version: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    visibility: Mapped[str] = mapped_column(Text, server_default=text("'circle'"))
    supersedes_id: Mapped[uuid.UUID | None] = _uuid(True)
    correction_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = _uuid()
    created_at: Mapped[datetime] = _when()


class SessionAddendum(Base):
    __tablename__ = "session_addendum"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_session_addendum_org_id"),
        ForeignKeyConstraint(["org_id", "session_id", "recap_id"],
                             ["recap_revision.org_id", "recap_revision.session_id", "recap_revision.id"],
                             name="fk_session_addendum_recap", ondelete="RESTRICT"),
        ForeignKeyConstraint(["org_id", "source_checkin_id", "source_revision_id"],
                             ["checkin_revision.org_id", "checkin_revision.checkin_id", "checkin_revision.id"],
                             name="fk_session_addendum_source_revision", ondelete="RESTRICT"),
        _member("author_principal_id", "fk_session_addendum_author"),
        CheckConstraint("content ~ '[^[:space:]]' AND char_length(content) <= 4000",
                        name="ck_session_addendum_content"),
        CheckConstraint("scope IN ('circle','facilitators')", name="ck_session_addendum_scope"),
        CheckConstraint("(source_checkin_id IS NULL) = (source_revision_id IS NULL)",
                        name="ck_session_addendum_source"),
        Index("ix_session_addendum_recap", "org_id", "recap_id", "created_at", "id"),
    )
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    session_id: Mapped[uuid.UUID] = _uuid()
    recap_id: Mapped[uuid.UUID] = _uuid()
    author_principal_id: Mapped[uuid.UUID] = _uuid()
    content: Mapped[str] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(Text, server_default=text("'circle'"))
    source_checkin_id: Mapped[uuid.UUID | None] = _uuid(True)
    source_revision_id: Mapped[uuid.UUID | None] = _uuid(True)
    created_at: Mapped[datetime] = _when()
