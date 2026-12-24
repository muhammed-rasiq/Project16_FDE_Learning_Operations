"""P03 daily learning-circle operations: sessions, one agenda, follow-ups, recaps and addenda.

- session: one occurrence of a circle's live, hybrid or asynchronous meeting. starts_at is UTC; timezone is
  the circle's IANA zone at creation and cadence_version the cadence it came from. Planned -> Open ->
  Closed -> Published; Planned or Open -> Cancelled with a reason. One non-cancelled session per circle
  and start time.
- agenda_item: one ordered queue per session for every origin: 'async' (a P02 update pinned to its exact
  revision), 'live' (a topic raised in the session) and 'carried' (an existing follow-up carried forward).
  The same update or follow-up appears at most once per session, so carrying never duplicates a commitment.
- followup_item: an owned commitment from a session, optionally from one agenda item.
- recap_revision: the facilitator's recap and its frozen snapshot. Append-only; a correction is a successor
  revision that names the revision it supersedes and why (single linear chain).
- session_addendum: a late addition to a published recap, kept apart from the original. Append-only.

Composite (org_id, ...) keys keep every link inside one organization and, where it matters, inside one
session. No attendance is stored anywhere.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0004_p03_sessions"
down_revision = "0003_p02_checkins"
branch_labels = None
depends_on = None


def _id():
    return sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _org():
    return sa.Column("org_id", UUID(as_uuid=True), sa.ForeignKey("organization.id", ondelete="RESTRICT"),
                     nullable=False)


def _uuid(name, nullable=False):
    return sa.Column(name, UUID(as_uuid=True), nullable=nullable)


def _now(name, nullable=False):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable,
                     server_default=None if nullable else sa.text("now()"))


def _version():
    return sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1"))


def _member_fk(column, name):
    return sa.ForeignKeyConstraint(["org_id", column], ["membership.org_id", "membership.principal_id"],
                                   name=name, ondelete="RESTRICT")


def upgrade():
    op.create_table(
        "session",
        _id(), _org(),
        _uuid("circle_id"),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("cadence_version", sa.Integer(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False, server_default=sa.text("60")),
        sa.Column("state", sa.Text(), nullable=False, server_default=sa.text("'planned'")),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        _uuid("created_by"),
        _version(),
        _now("created_at"), _now("opened_at", True), _now("closed_at", True), _now("published_at", True),
        _now("cancelled_at", True),
        sa.UniqueConstraint("org_id", "id", name="uq_session_org_id"),
        sa.ForeignKeyConstraint(["org_id", "circle_id"], ["circle.org_id", "circle.id"],
                                name="fk_session_circle", ondelete="RESTRICT"),
        _member_fk("created_by", "fk_session_created_by"),
        sa.CheckConstraint("mode IN ('live','hybrid','async')", name="ck_session_mode"),
        sa.CheckConstraint("state IN ('planned','open','closed','published','cancelled')", name="ck_session_state"),
        sa.CheckConstraint("char_length(timezone) BETWEEN 1 AND 64", name="ck_session_timezone"),
        sa.CheckConstraint("cadence_version > 0 AND version > 0", name="ck_session_versions"),
        sa.CheckConstraint("duration_minutes BETWEEN 5 AND 480", name="ck_session_duration"),
        sa.CheckConstraint("(state = 'cancelled') = (cancel_reason IS NOT NULL AND cancelled_at IS NOT NULL)",
                           name="ck_session_cancellation"),
        sa.CheckConstraint("cancel_reason IS NULL OR cancel_reason ~ '[^[:space:]]' "
                           "AND char_length(cancel_reason) <= 500",
                           name="ck_session_cancel_reason"),
        sa.CheckConstraint("(state IN ('closed','published')) <= (opened_at IS NOT NULL AND closed_at IS NOT NULL)",
                           name="ck_session_closed_times"),
        sa.CheckConstraint("(state = 'published') = (published_at IS NOT NULL)", name="ck_session_published"),
    )
    op.create_index("uq_session_circle_start", "session", ["org_id", "circle_id", "starts_at"], unique=True,
                    postgresql_where=sa.text("state <> 'cancelled'"))
    op.create_index("ix_session_circle_starts", "session", ["org_id", "circle_id", "starts_at", "id"])

    op.create_table(
        "followup_item",
        _id(), _org(),
        _uuid("session_id"),
        _uuid("agenda_item_id", True),
        _uuid("owner_principal_id"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("state", sa.Text(), nullable=False, server_default=sa.text("'open'")),
        _uuid("created_by"),
        _version(),
        _now("created_at"), _now("closed_at", True),
        sa.UniqueConstraint("org_id", "id", name="uq_followup_item_org_id"),
        sa.ForeignKeyConstraint(["org_id", "session_id"], ["session.org_id", "session.id"],
                                name="fk_followup_item_session", ondelete="RESTRICT"),
        _member_fk("owner_principal_id", "fk_followup_item_owner"),
        _member_fk("created_by", "fk_followup_item_created_by"),
        sa.CheckConstraint("title ~ '[^[:space:]]' AND char_length(title) <= 280", name="ck_followup_item_title"),
        sa.CheckConstraint("state IN ('open','done','dropped')", name="ck_followup_item_state"),
        sa.CheckConstraint("(state = 'open') = (closed_at IS NULL)", name="ck_followup_item_closed"),
        sa.CheckConstraint("version > 0", name="ck_followup_item_version"),
    )
    op.create_index("ix_followup_item_owner", "followup_item", ["org_id", "owner_principal_id", "state"])

    op.create_table(
        "agenda_item",
        _id(), _org(),
        _uuid("session_id"),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        _uuid("source_checkin_id", True),
        _uuid("source_revision_id", True),
        _uuid("carried_followup_id", True),
        sa.Column("topic", sa.Text(), nullable=True),
        sa.Column("decision", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'queued'")),
        sa.Column("early", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("timebox_minutes", sa.Integer(), nullable=True),
        _uuid("added_by"),
        _version(),
        _now("created_at"), _now("updated_at"),
        sa.UniqueConstraint("org_id", "id", name="uq_agenda_item_org_id"),
        sa.UniqueConstraint("org_id", "session_id", "id", name="uq_agenda_item_session_id"),
        sa.UniqueConstraint("session_id", "position", name="uq_agenda_item_position",
                            deferrable=True, initially="DEFERRED"),
        sa.ForeignKeyConstraint(["org_id", "session_id"], ["session.org_id", "session.id"],
                                name="fk_agenda_item_session", ondelete="RESTRICT"),
        # Pin the exact P02 revision, and only a revision of that same check-in.
        sa.ForeignKeyConstraint(["org_id", "source_checkin_id", "source_revision_id"],
                                ["checkin_revision.org_id", "checkin_revision.checkin_id", "checkin_revision.id"],
                                name="fk_agenda_item_source_revision", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["org_id", "carried_followup_id"], ["followup_item.org_id", "followup_item.id"],
                                name="fk_agenda_item_carried_followup", ondelete="RESTRICT"),
        _member_fk("added_by", "fk_agenda_item_added_by"),
        sa.CheckConstraint("origin IN ('async','live','carried')", name="ck_agenda_item_origin"),
        sa.CheckConstraint(
            "(origin = 'async') = (source_checkin_id IS NOT NULL AND source_revision_id IS NOT NULL) "
            "AND (origin = 'carried') = (carried_followup_id IS NOT NULL) "
            "AND (origin <> 'live' OR topic IS NOT NULL)", name="ck_agenda_item_source"),
        sa.CheckConstraint("topic IS NULL OR topic ~ '[^[:space:]]' AND char_length(topic) <= 280",
                           name="ck_agenda_item_topic"),
        sa.CheckConstraint("decision IS NULL OR char_length(decision) <= 4000", name="ck_agenda_item_decision"),
        sa.CheckConstraint("status IN ('queued','discussing','discussed','parked')", name="ck_agenda_item_status"),
        sa.CheckConstraint("timebox_minutes IS NULL OR timebox_minutes BETWEEN 1 AND 240",
                           name="ck_agenda_item_timebox"),
        sa.CheckConstraint("position > 0 AND version > 0", name="ck_agenda_item_numbers"),
    )
    op.create_index("uq_agenda_item_source", "agenda_item", ["session_id", "source_checkin_id"], unique=True,
                    postgresql_where=sa.text("source_checkin_id IS NOT NULL"))
    op.create_index("uq_agenda_item_carried", "agenda_item", ["session_id", "carried_followup_id"], unique=True,
                    postgresql_where=sa.text("carried_followup_id IS NOT NULL"))
    # A follow-up raised from an agenda item must come from an item of the same session.
    op.create_foreign_key("fk_followup_item_agenda_item", "followup_item", "agenda_item",
                          ["org_id", "session_id", "agenda_item_id"], ["org_id", "session_id", "id"],
                          ondelete="RESTRICT")

    op.create_table(
        "recap_revision",
        _id(), _org(),
        _uuid("session_id"),
        sa.Column("content_version", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("visibility", sa.Text(), nullable=False, server_default=sa.text("'circle'")),
        _uuid("supersedes_id", True),
        sa.Column("correction_reason", sa.Text(), nullable=True),
        _uuid("created_by"),
        _now("created_at"),
        sa.UniqueConstraint("org_id", "id", name="uq_recap_revision_org_id"),
        sa.UniqueConstraint("org_id", "session_id", "id", name="uq_recap_revision_session_id"),
        sa.UniqueConstraint("session_id", "content_version", name="uq_recap_revision_version"),
        sa.UniqueConstraint("supersedes_id", name="uq_recap_revision_supersedes"),
        sa.ForeignKeyConstraint(["org_id", "session_id"], ["session.org_id", "session.id"],
                                name="fk_recap_revision_session", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["org_id", "session_id", "supersedes_id"],
                                ["recap_revision.org_id", "recap_revision.session_id", "recap_revision.id"],
                                name="fk_recap_revision_supersedes"),  # NO ACTION: checked per statement
        _member_fk("created_by", "fk_recap_revision_created_by"),
        sa.CheckConstraint("content ~ '[^[:space:]]' AND char_length(content) <= 8000",
                           name="ck_recap_revision_content"),
        sa.CheckConstraint("visibility IN ('circle','facilitators')", name="ck_recap_revision_visibility"),
        sa.CheckConstraint("(content_version = 1) = (supersedes_id IS NULL) "
                           "AND (supersedes_id IS NULL) = (correction_reason IS NULL)", name="ck_recap_revision_chain"),
        sa.CheckConstraint("correction_reason IS NULL OR correction_reason ~ '[^[:space:]]' "
                           "AND char_length(correction_reason) <= 500", name="ck_recap_revision_reason"),
        sa.CheckConstraint("content_version > 0", name="ck_recap_revision_number"),
    )

    op.create_table(
        "session_addendum",
        _id(), _org(),
        _uuid("session_id"),
        _uuid("recap_id"),
        _uuid("author_principal_id"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False, server_default=sa.text("'circle'")),
        _uuid("source_checkin_id", True),
        _uuid("source_revision_id", True),
        _now("created_at"),
        sa.UniqueConstraint("org_id", "id", name="uq_session_addendum_org_id"),
        sa.ForeignKeyConstraint(["org_id", "session_id", "recap_id"],
                                ["recap_revision.org_id", "recap_revision.session_id", "recap_revision.id"],
                                name="fk_session_addendum_recap", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["org_id", "source_checkin_id", "source_revision_id"],
                                ["checkin_revision.org_id", "checkin_revision.checkin_id", "checkin_revision.id"],
                                name="fk_session_addendum_source_revision", ondelete="RESTRICT"),
        _member_fk("author_principal_id", "fk_session_addendum_author"),
        sa.CheckConstraint("content ~ '[^[:space:]]' AND char_length(content) <= 4000",
                           name="ck_session_addendum_content"),
        sa.CheckConstraint("scope IN ('circle','facilitators')", name="ck_session_addendum_scope"),
        sa.CheckConstraint("(source_checkin_id IS NULL) = (source_revision_id IS NULL)",
                           name="ck_session_addendum_source"),
    )
    op.create_index("ix_session_addendum_recap", "session_addendum", ["org_id", "recap_id", "created_at", "id"])

    # Recaps and addenda are append-only (reuses the P02 trigger function).
    for table in ("recap_revision", "session_addendum"):
        op.execute(f"CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION fde_append_only()")


def downgrade():
    for table in ("session_addendum", "recap_revision"):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_append_only ON {table}")
    op.drop_table("session_addendum")
    op.drop_table("recap_revision")
    op.drop_constraint("fk_followup_item_agenda_item", "followup_item", type_="foreignkey")
    op.drop_table("agenda_item")
    op.drop_table("followup_item")
    op.drop_table("session")
