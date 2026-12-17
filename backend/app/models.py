"""SQLAlchemy 2 models for the P01 organization scope (migration 0002_p01_org_scope).

The migration is the source of truth for the schema; tests compare these models
against the migrated database so the two cannot drift silently.
"""
import uuid
from datetime import datetime

from sqlalchemy import (CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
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
