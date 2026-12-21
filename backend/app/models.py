"""SQLAlchemy 2 models for P01 (0002_p01_org_scope) and P02 (0003_p02_checkins).

The migration is the source of truth for the schema; tests compare these models
against the migrated database so the two cannot drift silently.
"""
import uuid
from datetime import date, datetime

from sqlalchemy import (CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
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
