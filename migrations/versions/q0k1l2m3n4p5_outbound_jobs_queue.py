"""Add outbound_jobs persistent queue and outbound_session_leases tables

Revision ID: q0k1l2m3n4p5
Revises: p9j0k1l2m3n4
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "q0k1l2m3n4p5"
down_revision = "p9j0k1l2m3n4"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "outbound_session_leases" not in existing_tables:
        op.create_table(
            "outbound_session_leases",
            sa.Column("session", sa.String(length=120), nullable=False),
            sa.Column("claimed_by", sa.String(length=120), nullable=True),
            sa.Column("job_id", pg.UUID(as_uuid=False), nullable=True),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("cooldown_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("circuit_open", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("reconnect_required", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("consecutive_errors", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_error_code", sa.String(length=64), nullable=False, server_default=""),
            sa.Column("last_error_detail", sa.Text(), nullable=False, server_default=""),
            sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("warmup_started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.PrimaryKeyConstraint("session"),
        )
        op.create_index("ix_outbound_session_leases_lease_expires_at", "outbound_session_leases", ["lease_expires_at"])
        op.create_index("ix_outbound_session_leases_cooldown_until", "outbound_session_leases", ["cooldown_until"])

    if "outbound_jobs" not in existing_tables:
        op.create_table(
            "outbound_jobs",
            sa.Column("id", pg.UUID(as_uuid=False), nullable=False),
            sa.Column("session", sa.String(length=120), nullable=False),
            sa.Column("account_id", sa.BigInteger(), nullable=True),
            sa.Column("agent_id", sa.BigInteger(), nullable=True),
            sa.Column("contact_id", sa.BigInteger(), nullable=False),
            sa.Column("conversation_id", sa.BigInteger(), nullable=True),
            sa.Column("message_id", sa.BigInteger(), nullable=True),
            sa.Column("chat_jid", sa.String(length=120), nullable=False),
            sa.Column("payload", pg.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("state", sa.String(length=20), nullable=False, server_default="queued"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("claimed_by", sa.String(length=120), nullable=True),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("provider_message_id", sa.String(length=120), nullable=True),
            sa.Column("provider_response", pg.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column("error_code", sa.String(length=64), nullable=True),
            sa.Column("error_detail", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
            sa.CheckConstraint(
                "state IN ('queued','processing','sent','failed','uncertain','blocked')",
                name="ck_outbound_job_state",
            ),
            sa.ForeignKeyConstraint(["account_id"], ["user_accounts.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["agent_id"], ["user_accounts.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["contact_id"], ["client_contacts.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["message_id"], ["messages.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("provider_message_id", name="uq_outbound_jobs_provider_message_id"),
        )
        op.create_index("ix_outbound_jobs_session", "outbound_jobs", ["session"])
        op.create_index("ix_outbound_jobs_account_id", "outbound_jobs", ["account_id"])
        op.create_index("ix_outbound_jobs_agent_id", "outbound_jobs", ["agent_id"])
        op.create_index("ix_outbound_jobs_contact_id", "outbound_jobs", ["contact_id"])
        op.create_index("ix_outbound_jobs_conversation_id", "outbound_jobs", ["conversation_id"])
        op.create_index("ix_outbound_jobs_message_id", "outbound_jobs", ["message_id"])
        op.create_index("ix_outbound_jobs_chat_jid", "outbound_jobs", ["chat_jid"])
        op.create_index("ix_outbound_jobs_state", "outbound_jobs", ["state"])
        op.create_index("ix_outbound_jobs_next_attempt_at", "outbound_jobs", ["next_attempt_at"])
        op.create_index("ix_outbound_jobs_lease_expires_at", "outbound_jobs", ["lease_expires_at"])
        op.create_index("ix_outbound_jobs_provider_message_id", "outbound_jobs", ["provider_message_id"], unique=True)
        op.create_index("ix_outbound_jobs_created_at", "outbound_jobs", ["created_at"])
        op.create_index("ix_outbound_jobs_sent_at", "outbound_jobs", ["sent_at"])
        op.create_index("ix_outbound_jobs_session_state_next", "outbound_jobs", ["session", "state", "next_attempt_at"])


def downgrade():
    op.drop_index("ix_outbound_jobs_session_state_next", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_sent_at", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_created_at", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_provider_message_id", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_lease_expires_at", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_next_attempt_at", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_state", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_chat_jid", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_message_id", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_conversation_id", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_contact_id", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_agent_id", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_account_id", table_name="outbound_jobs")
    op.drop_index("ix_outbound_jobs_session", table_name="outbound_jobs")
    op.drop_table("outbound_jobs")

    op.drop_index("ix_outbound_session_leases_cooldown_until", table_name="outbound_session_leases")
    op.drop_index("ix_outbound_session_leases_lease_expires_at", table_name="outbound_session_leases")
    op.drop_table("outbound_session_leases")
