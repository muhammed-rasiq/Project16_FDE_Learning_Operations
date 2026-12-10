"""FDE Learning Operations P00 synthetic foundation."""
from alembic import op
import sqlalchemy as sa

revision = "0001_fde_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "foundation_sample",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("label", sa.Text(), nullable=False, unique=True),
    )
    op.create_table(
        "probe_job",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("idempotency_key", sa.Text(), nullable=False, unique=True),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "(state='queued' AND completed_at IS NULL) OR "
            "(state='succeeded' AND completed_at IS NOT NULL)",
            name="ck_probe_job_state",
        ),
    )
    op.create_table(
        "worker_heartbeat",
        sa.Column("worker_id", sa.Text(), primary_key=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    for table in ("worker_heartbeat", "probe_job", "foundation_sample"):
        op.drop_table(table)
