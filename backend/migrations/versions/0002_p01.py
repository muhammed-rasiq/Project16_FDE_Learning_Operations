"""P01 organizations, identity boundary, circles and project references.

Every organization-owned row carries org_id. Child rows reference their parents
through composite (org_id, id) foreign keys, so a row can never point at an
object that belongs to another organization. Grants keep history: revocation
closes valid_until instead of deleting the row.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0002_p01_org_scope"
down_revision = "0001_fde_foundation"
branch_labels = None
depends_on = None


def _id():
    return sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _ts(name, nullable=False):
    default = None if nullable else sa.text("now()")
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, server_default=default)


def _version():
    return sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1"))


def _org(nullable=False):
    return sa.Column("org_id", UUID(as_uuid=True), sa.ForeignKey("organization.id", ondelete="RESTRICT"),
                     nullable=nullable)


def _principal(name, nullable=True):
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey("principal.id", ondelete="RESTRICT"),
                     nullable=nullable)


def upgrade():
    op.create_table(
        "organization",
        _id(),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        _ts("created_at"),
        sa.UniqueConstraint("key", name="uq_organization_key"),
        sa.CheckConstraint("key ~ '^[a-z0-9][a-z0-9-]{1,62}$'", name="ck_organization_key"),
    )

    op.create_table(
        "principal",
        _id(),
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        _ts("created_at"),
        sa.UniqueConstraint("issuer", "subject", name="uq_principal_issuer_subject"),
        sa.CheckConstraint("issuer <> '' AND subject <> ''", name="ck_principal_identity"),
    )

    op.create_table(
        "membership",
        _id(),
        _org(),
        _principal("principal_id", nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'invited'")),
        _version(),
        _principal("invited_by_principal_id"),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("org_id", "principal_id", name="uq_membership_org_principal"),
        sa.UniqueConstraint("org_id", "id", name="uq_membership_org_id"),
        sa.CheckConstraint("status IN ('invited','active','suspended','removed')", name="ck_membership_status"),
        sa.CheckConstraint("version > 0", name="ck_membership_version"),
    )

    op.create_table(
        "circle",
        _id(),
        _org(),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("cadence", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("cadence_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'active'")),
        _version(),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("org_id", "key", name="uq_circle_org_key"),
        sa.UniqueConstraint("org_id", "id", name="uq_circle_org_id"),
        sa.CheckConstraint("timezone <> ''", name="ck_circle_timezone"),
        sa.CheckConstraint("status IN ('active','archived')", name="ck_circle_status"),
        sa.CheckConstraint("cadence_version > 0 AND version > 0", name="ck_circle_versions"),
    )

    op.create_table(
        "project_ref",
        _id(),
        _org(),
        sa.Column("source_kind", sa.Text(), nullable=False),
        sa.Column("external_key", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("classification", sa.Text(), nullable=False, server_default=sa.text("'restricted'")),
        _version(),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("org_id", "source_kind", "external_key", name="uq_project_ref_org_source_key"),
        sa.UniqueConstraint("org_id", "id", name="uq_project_ref_org_id"),
        sa.CheckConstraint("source_kind IN ('synthetic','manual')", name="ck_project_ref_source_kind"),
        sa.CheckConstraint("external_key <> ''", name="ck_project_ref_external_key"),
        sa.CheckConstraint("classification IN ('internal','restricted','confidential')",
                           name="ck_project_ref_classification"),
        sa.CheckConstraint("version > 0", name="ck_project_ref_version"),
    )

    op.create_table(
        "circle_member",
        _id(),
        _org(),
        sa.Column("circle_id", UUID(as_uuid=True), nullable=False),
        sa.Column("principal_id", UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.Text(), nullable=False, server_default=sa.text("'learner'")),
        _ts("joined_at"),
        _ts("left_at", nullable=True),
        _version(),
        sa.UniqueConstraint("org_id", "id", name="uq_circle_member_org_id"),
        sa.ForeignKeyConstraint(["org_id", "circle_id"], ["circle.org_id", "circle.id"],
                                name="fk_circle_member_circle", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["org_id", "principal_id"], ["membership.org_id", "membership.principal_id"],
                                name="fk_circle_member_membership", ondelete="RESTRICT"),
        sa.CheckConstraint("role IN ('learner','facilitator','mentor')", name="ck_circle_member_role"),
        sa.CheckConstraint("left_at IS NULL OR left_at >= joined_at", name="ck_circle_member_period"),
        sa.CheckConstraint("version > 0", name="ck_circle_member_version"),
    )
    op.create_index("uq_circle_member_active", "circle_member", ["circle_id", "principal_id"], unique=True,
                    postgresql_where=sa.text("left_at IS NULL"))

    # Authority grants. scope_id is the contract field; circle_id / project_ref_id
    # duplicate it so the database can enforce same-organization ownership.
    op.create_table(
        "role_grant",
        _id(),
        _org(),
        sa.Column("principal_id", UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("scope_type", sa.Text(), nullable=False),
        sa.Column("scope_id", UUID(as_uuid=True), nullable=False),
        sa.Column("circle_id", UUID(as_uuid=True), nullable=True),
        sa.Column("project_ref_id", UUID(as_uuid=True), nullable=True),
        _ts("valid_from"),
        _ts("valid_until", nullable=True),
        _version(),
        _principal("granted_by_principal_id"),
        _principal("revoked_by_principal_id"),
        _ts("created_at"),
        sa.ForeignKeyConstraint(["org_id", "principal_id"], ["membership.org_id", "membership.principal_id"],
                                name="fk_role_grant_membership", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["org_id", "circle_id"], ["circle.org_id", "circle.id"],
                                name="fk_role_grant_circle", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["org_id", "project_ref_id"], ["project_ref.org_id", "project_ref.id"],
                                name="fk_role_grant_project_ref", ondelete="RESTRICT"),
        sa.CheckConstraint(
            "(scope_type = 'organization' AND scope_id = org_id AND circle_id IS NULL AND project_ref_id IS NULL)"
            " OR (scope_type = 'circle' AND circle_id IS NOT NULL AND scope_id = circle_id"
            " AND project_ref_id IS NULL)"
            " OR (scope_type = 'project' AND project_ref_id IS NOT NULL AND scope_id = project_ref_id"
            " AND circle_id IS NULL)",
            name="ck_role_grant_scope"),
        sa.CheckConstraint(
            "(role = 'org_admin' AND scope_type = 'organization')"
            " OR (role IN ('facilitator','mentor') AND scope_type = 'circle')"
            " OR (role = 'project_owner' AND scope_type = 'project')",
            name="ck_role_grant_role_scope"),
        sa.CheckConstraint("valid_until IS NULL OR valid_until >= valid_from", name="ck_role_grant_period"),
        sa.CheckConstraint("version > 0", name="ck_role_grant_version"),
    )
    op.create_index("uq_role_grant_active", "role_grant",
                    ["org_id", "principal_id", "role", "scope_type", "scope_id"], unique=True,
                    postgresql_where=sa.text("valid_until IS NULL"))
    op.create_index("ix_role_grant_principal_active", "role_grant", ["org_id", "principal_id"],
                    postgresql_where=sa.text("valid_until IS NULL"))

    op.create_table(
        "project_grant",
        _id(),
        _org(),
        sa.Column("project_ref_id", UUID(as_uuid=True), nullable=False),
        sa.Column("principal_id", UUID(as_uuid=True), nullable=False),
        sa.Column("rights", sa.Text(), nullable=False, server_default=sa.text("'view'")),
        _ts("valid_from"),
        _ts("valid_until", nullable=True),
        _version(),
        _principal("granted_by_principal_id"),
        _principal("revoked_by_principal_id"),
        _ts("created_at"),
        sa.ForeignKeyConstraint(["org_id", "project_ref_id"], ["project_ref.org_id", "project_ref.id"],
                                name="fk_project_grant_project_ref", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["org_id", "principal_id"], ["membership.org_id", "membership.principal_id"],
                                name="fk_project_grant_membership", ondelete="RESTRICT"),
        sa.CheckConstraint("rights IN ('view','contribute','manage')", name="ck_project_grant_rights"),
        sa.CheckConstraint("valid_until IS NULL OR valid_until >= valid_from", name="ck_project_grant_period"),
        sa.CheckConstraint("version > 0", name="ck_project_grant_version"),
    )
    op.create_index("uq_project_grant_active", "project_grant", ["project_ref_id", "principal_id"], unique=True,
                    postgresql_where=sa.text("valid_until IS NULL"))

    op.create_table(
        "audit_event",
        _id(),
        _org(),
        _principal("actor_principal_id"),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=False),
        sa.Column("target_id", UUID(as_uuid=True), nullable=True),
        sa.Column("target_version", sa.Integer(), nullable=True),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("correlation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("details", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        _ts("created_at"),
        sa.CheckConstraint("result IN ('success','denied','conflict','invalid')", name="ck_audit_event_result"),
    )
    op.create_index("ix_audit_event_org_created", "audit_event", ["org_id", "created_at", "id"])

    op.create_table(
        "idempotency_record",
        _org(),
        sa.Column("principal_id", UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=False),
        sa.Column("response_body", JSONB(), nullable=False),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("org_id", "principal_id", "idempotency_key", name="pk_idempotency_record"),
        sa.ForeignKeyConstraint(["org_id", "principal_id"], ["membership.org_id", "membership.principal_id"],
                                name="fk_idempotency_record_membership", ondelete="RESTRICT"),
        sa.CheckConstraint("length(idempotency_key) BETWEEN 8 AND 128", name="ck_idempotency_key_length"),
    )

    # Server-side session for the identity adapter (A02). Only hashes are stored.
    op.create_table(
        "app_session",
        _id(),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("csrf_hash", sa.Text(), nullable=False),
        _principal("principal_id", nullable=False),
        sa.Column("active_org_id", UUID(as_uuid=True), sa.ForeignKey("organization.id", ondelete="RESTRICT"),
                  nullable=True),
        _ts("created_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        _ts("revoked_at", nullable=True),
        sa.UniqueConstraint("token_hash", name="uq_app_session_token_hash"),
        sa.CheckConstraint("expires_at > created_at", name="ck_app_session_expiry"),
    )


def downgrade():
    for table in ("app_session", "idempotency_record", "audit_event", "project_grant", "role_grant",
                  "circle_member", "project_ref", "circle", "membership", "principal", "organization"):
        op.drop_table(table)
