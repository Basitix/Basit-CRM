"""Add system_events, sync_checkpoints, property_inquiries, and link_preview_cache retry columns

Revision ID: s2m3n4p5q6r7
Revises: r1l2m3n4p5q6
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "s2m3n4p5q6r7"
down_revision = "r1l2m3n4p5q6"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    lp_cols = {c["name"] for c in inspector.get_columns("link_preview_cache")}
    if "attempts" not in lp_cols:
        op.add_column("link_preview_cache", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
    if "next_attempt_at" not in lp_cols:
        op.add_column("link_preview_cache", sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True))
    if "last_error" not in lp_cols:
        op.add_column("link_preview_cache", sa.Column("last_error", sa.String(length=300), nullable=False, server_default=""))
    lp_indexes = {idx["name"] for idx in inspector.get_indexes("link_preview_cache")}
    if "ix_link_preview_cache_next_attempt_at" not in lp_indexes:
        op.create_index("ix_link_preview_cache_next_attempt_at", "link_preview_cache", ["next_attempt_at"], unique=False)

    tables = set(inspector.get_table_names())

    if "system_events" not in tables:
        op.create_table(
            "system_events",
            sa.Column("id", sa.BigInteger(), nullable=False),
            sa.Column("kind", sa.String(length=24), nullable=False),
            sa.Column("line_id", sa.BigInteger(), nullable=True),
            sa.Column("agent_id", sa.BigInteger(), nullable=True),
            sa.Column("session_name", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("source_key", sa.String(length=128), nullable=False, server_default=""),
            sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("end_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("reason", sa.String(length=300), nullable=False, server_default=""),
            sa.Column("meta", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("kind IN ('whatsapp_down','scrape_failed')", name="ck_system_event_kind"),
            sa.ForeignKeyConstraint(["agent_id"], ["user_accounts.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["line_id"], ["whatsapp_phone_numbers.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_system_events_kind", "system_events", ["kind"], unique=False)
        op.create_index("ix_system_events_line_id", "system_events", ["line_id"], unique=False)
        op.create_index("ix_system_events_agent_id", "system_events", ["agent_id"], unique=False)
        op.create_index("ix_system_events_source_key", "system_events", ["source_key"], unique=False)
        op.create_index("ix_system_events_start_at", "system_events", ["start_at"], unique=False)
        op.create_index("ix_system_events_end_at", "system_events", ["end_at"], unique=False)
        op.create_index("ix_system_events_kind_line_start", "system_events", ["kind", "line_id", "start_at"], unique=False)
        op.create_index("ix_system_events_kind_agent_start", "system_events", ["kind", "agent_id", "start_at"], unique=False)
        op.create_index(
            "uq_system_events_open_wa_down",
            "system_events",
            ["line_id"],
            unique=True,
            postgresql_where=sa.text("kind = 'whatsapp_down' AND end_at IS NULL AND line_id IS NOT NULL"),
        )

    if "sync_checkpoints" not in tables:
        op.create_table(
            "sync_checkpoints",
            sa.Column("id", sa.BigInteger(), nullable=False),
            sa.Column("line_id", sa.BigInteger(), nullable=False),
            sa.Column("agent_id", sa.BigInteger(), nullable=True),
            sa.Column("session_name", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("tracking_started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_retrieved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_retrieved_message_id", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("last_processed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_processed_message_id", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("last_processed_db_id", sa.BigInteger(), nullable=True),
            sa.Column("processing_state", sa.String(length=20), nullable=False, server_default="idle"),
            sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_disconnect_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_reconnect_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("processing_state IN ('idle','processing','interrupted','failed')", name="ck_sync_checkpoint_state"),
            sa.ForeignKeyConstraint(["agent_id"], ["user_accounts.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["line_id"], ["whatsapp_phone_numbers.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("line_id"),
        )
        op.create_index("ix_sync_checkpoints_agent_id", "sync_checkpoints", ["agent_id"], unique=False)

    if "property_inquiries" not in tables:
        op.create_table(
            "property_inquiries",
            sa.Column("id", sa.BigInteger(), nullable=False),
            sa.Column("contact_id", sa.BigInteger(), nullable=False),
            sa.Column("conversation_id", sa.BigInteger(), nullable=False),
            sa.Column("line_id", sa.BigInteger(), nullable=True),
            sa.Column("agent_id", sa.BigInteger(), nullable=True),
            sa.Column("property_code", sa.String(length=64), nullable=False),
            sa.Column("source", sa.String(length=24), nullable=False, server_default="post_text"),
            sa.Column("source_url", sa.String(length=2048), nullable=False, server_default=""),
            sa.Column("trigger_message_id", sa.BigInteger(), nullable=False),
            sa.Column("inquired_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("window_end_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("replied_message_id", sa.BigInteger(), nullable=True),
            sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("is_replied", sa.Boolean(), nullable=False, server_default="false"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("source IN ('facebook_button','post_text','facebook_link')", name="ck_property_inquiry_source"),
            sa.ForeignKeyConstraint(["agent_id"], ["user_accounts.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["contact_id"], ["client_contacts.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["line_id"], ["whatsapp_phone_numbers.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["replied_message_id"], ["messages.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["trigger_message_id"], ["messages.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("trigger_message_id", "property_code", name="uq_inquiry_msg_property"),
        )
        op.create_index("ix_property_inquiries_contact_id", "property_inquiries", ["contact_id"], unique=False)
        op.create_index("ix_property_inquiries_conversation_id", "property_inquiries", ["conversation_id"], unique=False)
        op.create_index("ix_property_inquiries_line_id", "property_inquiries", ["line_id"], unique=False)
        op.create_index("ix_property_inquiries_agent_id", "property_inquiries", ["agent_id"], unique=False)
        op.create_index("ix_property_inquiries_property_code", "property_inquiries", ["property_code"], unique=False)
        op.create_index("ix_property_inquiries_trigger_message_id", "property_inquiries", ["trigger_message_id"], unique=False)
        op.create_index("ix_property_inquiries_inquired_at", "property_inquiries", ["inquired_at"], unique=False)
        op.create_index("ix_property_inquiries_window_end_at", "property_inquiries", ["window_end_at"], unique=False)
        op.create_index("ix_property_inquiries_replied_message_id", "property_inquiries", ["replied_message_id"], unique=False)
        op.create_index("ix_property_inquiries_is_replied", "property_inquiries", ["is_replied"], unique=False)
        op.create_index(
            "ix_inquiries_contact_prop_window",
            "property_inquiries",
            ["contact_id", "property_code", "inquired_at", "window_end_at"],
            unique=False,
        )
        op.create_index("ix_inquiries_agent_inquired", "property_inquiries", ["agent_id", "inquired_at"], unique=False)
        op.create_index(
            "ix_inquiries_conv_pending",
            "property_inquiries",
            ["conversation_id", "is_replied", "window_end_at"],
            unique=False,
        )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    for tbl in ("property_inquiries", "sync_checkpoints", "system_events"):
        if tbl in tables:
            op.drop_table(tbl)

    lp_indexes = {idx["name"] for idx in inspector.get_indexes("link_preview_cache")}
    if "ix_link_preview_cache_next_attempt_at" in lp_indexes:
        op.drop_index("ix_link_preview_cache_next_attempt_at", table_name="link_preview_cache")

    lp_cols = {c["name"] for c in inspector.get_columns("link_preview_cache")}
    for col in ("last_error", "next_attempt_at", "attempts"):
        if col in lp_cols:
            op.drop_column("link_preview_cache", col)
