"""P02 check-ins: live aggregate, immutable revisions and scoped evidence references.

- checkin is the live aggregate: one per author / circle / project (optional) / window while not withdrawn.
- checkin_revision rows are immutable (database trigger) and form a single linear chain per check-in,
  so two edits based on the same previous revision cannot both succeed.
- scoped_evidence_ref holds an opaque reference (a plain https repository link in P02, never fetched)
  with the classification recorded at the use site; also immutable.
- Composite (org_id, id) foreign keys, as in P01, keep every link inside one organization; the previous and
  latest revision links also include the check-in id, so both always belong to the same check-in.

Rows can only be deleted when the session explicitly sets fde.allow_purge = 'on' (test cleanup).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "0003_p02_checkins"
down_revision = "0002_p01_org_scope"
branch_labels = None
depends_on = None

INTENTS = "('learning','achievement','help','discussion','experience')"
SUMMARY_CHECK = "summary ~ '[^[:space:]]' AND char_length(summary) <= 280"
# https only, a host with no user-info ('@'), no whitespace; the link is stored, never fetched.
LINK_CHECK = "opaque_reference ~ '^https://[^\\s@/]+(/[^\\s]*)?$' AND char_length(opaque_reference) <= 2048"


def _id():
    return sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _org():
    return sa.Column("org_id", UUID(as_uuid=True), sa.ForeignKey("organization.id", ondelete="RESTRICT"),
                     nullable=False)


def upgrade():
    op.create_table(
        "checkin",
        _id(),
        _org(),
        sa.Column("circle_id", UUID(as_uuid=True), nullable=False),
        sa.Column("project_ref_id", UUID(as_uuid=True), nullable=True),
        sa.Column("author_principal_id", UUID(as_uuid=True), nullable=False),
        sa.Column("window_key", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("latest_revision_id", UUID(as_uuid=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("org_id", "id", name="uq_checkin_org_id"),
        sa.ForeignKeyConstraint(["org_id", "circle_id"], ["circle.org_id", "circle.id"],
                                name="fk_checkin_circle", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["org_id", "project_ref_id"], ["project_ref.org_id", "project_ref.id"],
                                name="fk_checkin_project_ref", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["org_id", "author_principal_id"], ["membership.org_id", "membership.principal_id"],
                                name="fk_checkin_author_membership", ondelete="RESTRICT"),
        sa.CheckConstraint("status IN ('draft','submitted','corrected','withdrawn')", name="ck_checkin_status"),
        sa.CheckConstraint("(status = 'withdrawn') = (withdrawn_at IS NOT NULL)", name="ck_checkin_withdrawn"),
        sa.CheckConstraint("version > 0", name="ck_checkin_version"),
    )
    # One live aggregate per author / circle / window, with and without a project.
    op.create_index("uq_checkin_live_project", "checkin",
                    ["org_id", "circle_id", "author_principal_id", "window_key", "project_ref_id"], unique=True,
                    postgresql_where=sa.text("status <> 'withdrawn' AND project_ref_id IS NOT NULL"))
    op.create_index("uq_checkin_live_general", "checkin",
                    ["org_id", "circle_id", "author_principal_id", "window_key"], unique=True,
                    postgresql_where=sa.text("status <> 'withdrawn' AND project_ref_id IS NULL"))
    op.create_index("ix_checkin_circle_window", "checkin", ["org_id", "circle_id", "window_key"])
    op.create_index("ix_checkin_author_updated", "checkin", ["org_id", "author_principal_id", "updated_at", "id"])

    op.create_table(
        "checkin_revision",
        _id(),
        _org(),
        sa.Column("checkin_id", UUID(as_uuid=True), nullable=False),
        sa.Column("previous_revision_id", UUID(as_uuid=True), nullable=True),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("intent", sa.Text(), nullable=True),
        sa.Column("visibility", sa.Text(), nullable=False, server_default=sa.text("'circle'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("org_id", "id", name="uq_checkin_revision_org_id"),
        # Target for same-check-in links: previous and latest revisions must belong to the same check-in.
        sa.UniqueConstraint("org_id", "checkin_id", "id", name="uq_checkin_revision_checkin_id"),
        sa.UniqueConstraint("checkin_id", "revision_number", name="uq_checkin_revision_number"),
        sa.UniqueConstraint("previous_revision_id", name="uq_checkin_revision_previous"),
        sa.ForeignKeyConstraint(["org_id", "checkin_id"], ["checkin.org_id", "checkin.id"],
                                name="fk_checkin_revision_checkin", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["org_id", "checkin_id", "previous_revision_id"],
                                ["checkin_revision.org_id", "checkin_revision.checkin_id", "checkin_revision.id"],
                                name="fk_checkin_revision_previous"),  # NO ACTION: checked per statement
        sa.CheckConstraint(SUMMARY_CHECK, name="ck_checkin_revision_summary"),
        sa.CheckConstraint("detail IS NULL OR char_length(detail) <= 4000", name="ck_checkin_revision_detail"),
        sa.CheckConstraint(f"intent IS NULL OR intent IN {INTENTS}", name="ck_checkin_revision_intent"),
        sa.CheckConstraint("visibility IN ('circle','private')", name="ck_checkin_revision_visibility"),
        sa.CheckConstraint("(revision_number = 1) = (previous_revision_id IS NULL)", name="ck_checkin_revision_chain"),
        sa.CheckConstraint("revision_number > 0", name="ck_checkin_revision_number"),
    )
    # The latest revision must be one of this check-in's own revisions.
    op.create_foreign_key("fk_checkin_latest_revision", "checkin", "checkin_revision",
                          ["org_id", "id", "latest_revision_id"], ["org_id", "checkin_id", "id"], ondelete="RESTRICT")

    op.create_table(
        "scoped_evidence_ref",
        _id(),
        _org(),
        sa.Column("revision_id", UUID(as_uuid=True), nullable=False),
        sa.Column("type", sa.Text(), nullable=False, server_default=sa.text("'repository_link'")),
        sa.Column("opaque_reference", sa.Text(), nullable=False),
        sa.Column("classification", sa.Text(), nullable=False, server_default=sa.text("'restricted'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["org_id", "revision_id"], ["checkin_revision.org_id", "checkin_revision.id"],
                                name="fk_scoped_evidence_ref_revision", ondelete="RESTRICT"),
        sa.CheckConstraint("type IN ('repository_link')", name="ck_scoped_evidence_ref_type"),
        sa.CheckConstraint(LINK_CHECK, name="ck_scoped_evidence_ref_link"),
        sa.CheckConstraint("classification IN ('internal','restricted','confidential')",
                           name="ck_scoped_evidence_ref_classification"),
    )
    op.create_index("ix_scoped_evidence_ref_revision", "scoped_evidence_ref", ["org_id", "revision_id"])

    # Revisions and evidence references are append-only.
    op.execute("""
        CREATE FUNCTION fde_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'DELETE' AND current_setting('fde.allow_purge', true) = 'on' THEN
            RETURN OLD;
          END IF;
          RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME USING ERRCODE = 'restrict_violation';
        END $$;
    """)
    for table in ("checkin_revision", "scoped_evidence_ref"):
        op.execute(f"CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION fde_append_only()")


def downgrade():
    for table in ("scoped_evidence_ref", "checkin_revision"):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_append_only ON {table}")
    op.execute("DROP FUNCTION IF EXISTS fde_append_only()")
    op.drop_table("scoped_evidence_ref")
    op.drop_constraint("fk_checkin_latest_revision", "checkin", type_="foreignkey")
    op.drop_table("checkin_revision")
    op.drop_table("checkin")
