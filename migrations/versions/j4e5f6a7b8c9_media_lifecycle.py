"""WhatsApp media lifecycle: variants, optimization stages, persistent jobs, pending deletions, maintenance runs

Revision ID: j4e5f6a7b8c9
Revises: i3d4e5f6a7b8
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "j4e5f6a7b8c9"
down_revision = "i3d4e5f6a7b8"
branch_labels = None
depends_on = None

NEW_COLUMNS = [
    sa.Column("original_name", sa.String(80)),
    sa.Column("thumb_name", sa.String(80)),
    sa.Column("preview_name", sa.String(80)),
    sa.Column("format", sa.String(10), nullable=False, server_default=""),
    sa.Column("width", sa.Integer()),
    sa.Column("height", sa.Integer()),
    sa.Column("original_size", sa.Integer()),
    sa.Column("original_width", sa.Integer()),
    sa.Column("original_height", sa.Integer()),
    sa.Column("checksum", sa.String(64), nullable=False, server_default=""),
    sa.Column("opt_stage", sa.SmallInteger(), nullable=False, server_default="0"),
    sa.Column("opt_status", sa.String(10), nullable=False, server_default="none"),
    sa.Column("opt_note", sa.String(200), nullable=False, server_default=""),
    sa.Column("protected", sa.Boolean(), nullable=False, server_default="false"),
    sa.Column("last_processed_at", sa.DateTime(timezone=True)),
    sa.Column("last_optimized_at", sa.DateTime(timezone=True)),
    sa.Column("original_deleted_at", sa.DateTime(timezone=True)),
]


def upgrade():
    # Existing rows: age is counted from the message's own timestamp, the best record of when it arrived.
    op.add_column("message_media", sa.Column("received_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE message_media mm SET received_at = m.timestamp FROM messages m WHERE m.id = mm.message_id")
    op.execute("UPDATE message_media SET received_at = now() WHERE received_at IS NULL")
    op.alter_column("message_media", "received_at", nullable=False)
    op.create_index("ix_message_media_received_at", "message_media", ["received_at"])
    for col in NEW_COLUMNS:
        op.add_column("message_media", col)
    # Files that were already stored are their own originals.
    op.execute("UPDATE message_media SET original_name = stored_name, original_size = size WHERE status = 'stored' AND stored_name IS NOT NULL")
    op.create_check_constraint("ck_media_opt_status", "message_media",
                               "opt_status IN ('none','queued','processing','done','failed','skipped')")

    op.create_table(
        "media_jobs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("media_id", sa.BigInteger(), sa.ForeignKey("message_media.id"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="queued"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("run_after", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("error", sa.String(300), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Integer()),
        sa.CheckConstraint("kind IN ('initial','monthly','yearly')", name="ck_media_job_kind"),
        sa.CheckConstraint("status IN ('queued','running','done','failed','skipped')", name="ck_media_job_status"),
    )
    op.create_index("ix_media_jobs_media_id", "media_jobs", ["media_id"])
    op.create_index("ix_media_jobs_queue", "media_jobs", ["status", "priority", "run_after"])
    op.create_index("uq_media_job_active", "media_jobs", ["media_id", "kind"], unique=True,
                    postgresql_where=sa.text("status IN ('queued','running')"))

    op.create_table(
        "media_pending_deletions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("media_id", sa.BigInteger(), sa.ForeignKey("message_media.id")),
        sa.Column("path", sa.String(120), nullable=False),
        sa.Column("reason", sa.String(30), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(300), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('pending','done','cancelled')", name="ck_pending_deletion_status"),
    )
    op.create_index("uq_pending_deletion_path", "media_pending_deletions", ["path"], unique=True,
                    postgresql_where=sa.text("status = 'pending'"))

    op.create_table(
        "maintenance_runs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("dry_run", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("trigger", sa.String(10), nullable=False, server_default="manual"),
        sa.Column("status", sa.String(10), nullable=False, server_default="queued"),
        sa.Column("step", sa.String(60), nullable=False, server_default=""),
        sa.Column("counters", JSONB(), nullable=False, server_default="{}"),
        sa.Column("report", JSONB(), nullable=False, server_default="{}"),
        sa.Column("error", sa.String(400), nullable=False, server_default=""),
        sa.Column("requested_by", sa.String(12)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('queued','running','done','failed')", name="ck_maintenance_status"),
    )
    op.create_index("uq_maintenance_active", "maintenance_runs", [sa.literal_column("(1)")], unique=True,
                    postgresql_where=sa.text("status IN ('queued','running')"))


def downgrade():
    # Downgrading forgets which file is the original; the preferred file (stored_name) is untouched and stays valid.
    op.drop_index("uq_maintenance_active", table_name="maintenance_runs")
    op.drop_table("maintenance_runs")
    op.drop_index("uq_pending_deletion_path", table_name="media_pending_deletions")
    op.drop_table("media_pending_deletions")
    op.drop_index("uq_media_job_active", table_name="media_jobs")
    op.drop_index("ix_media_jobs_queue", table_name="media_jobs")
    op.drop_index("ix_media_jobs_media_id", table_name="media_jobs")
    op.drop_table("media_jobs")
    op.drop_constraint("ck_media_opt_status", "message_media", type_="check")
    for col in reversed(NEW_COLUMNS):
        op.drop_column("message_media", col.name)
    op.drop_index("ix_message_media_received_at", table_name="message_media")
    op.drop_column("message_media", "received_at")
