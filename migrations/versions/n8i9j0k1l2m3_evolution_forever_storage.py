"""Evolution forever storage: scoped message deduplication and durable webhook ledger

Revision ID: n8i9j0k1l2m3
Revises: m7h8i9j0k1l2
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "n8i9j0k1l2m3"
down_revision = "m7h8i9j0k1l2"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    msg_uniques = inspector.get_unique_constraints("messages")
    for uc in msg_uniques:
        if list(uc.get("column_names") or []) == ["provider_message_id"] and uc.get("name"):
            op.drop_constraint(uc["name"], "messages", type_="unique")

    existing_msg_indexes = {idx["name"] for idx in inspector.get_indexes("messages")}
    if "ix_messages_provider_message_id" not in existing_msg_indexes:
        op.create_index("ix_messages_provider_message_id", "messages", ["provider_message_id"], unique=False)

    existing_uc_names = {uc["name"] for uc in inspector.get_unique_constraints("messages")}
    if "uq_msg_conv_provider_id" not in existing_uc_names:
        op.create_unique_constraint("uq_msg_conv_provider_id", "messages", ["conversation_id", "provider_message_id"])

    existing_tables = set(inspector.get_table_names())
    if "evolution_webhook_events" not in existing_tables:
        op.create_table(
            "evolution_webhook_events",
            sa.Column("id", sa.BigInteger(), nullable=False),
            sa.Column("instance_name", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("line_id", sa.BigInteger(), nullable=True),
            sa.Column("event_type", sa.String(length=64), nullable=False, server_default=""),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("payload", pg.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("stats", pg.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("error", sa.Text(), nullable=False, server_default=""),
            sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(["line_id"], ["whatsapp_phone_numbers.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.CheckConstraint("status IN ('pending','done','failed','ignored')", name="ck_evo_webhook_status"),
        )
        op.create_index("ix_evolution_webhook_events_instance_name", "evolution_webhook_events", ["instance_name"])
        op.create_index("ix_evolution_webhook_events_line_id", "evolution_webhook_events", ["line_id"])
        op.create_index("ix_evolution_webhook_events_event_type", "evolution_webhook_events", ["event_type"])
        op.create_index("ix_evolution_webhook_events_status", "evolution_webhook_events", ["status"])
        op.create_index("ix_evolution_webhook_events_received_at", "evolution_webhook_events", ["received_at"])
        op.create_index("ix_evo_webhook_status_received", "evolution_webhook_events", ["status", "received_at"])


def downgrade():
    op.drop_index("ix_evo_webhook_status_received", table_name="evolution_webhook_events")
    op.drop_index("ix_evolution_webhook_events_received_at", table_name="evolution_webhook_events")
    op.drop_index("ix_evolution_webhook_events_status", table_name="evolution_webhook_events")
    op.drop_index("ix_evolution_webhook_events_event_type", table_name="evolution_webhook_events")
    op.drop_index("ix_evolution_webhook_events_line_id", table_name="evolution_webhook_events")
    op.drop_index("ix_evolution_webhook_events_instance_name", table_name="evolution_webhook_events")
    op.drop_table("evolution_webhook_events")

    op.drop_constraint("uq_msg_conv_provider_id", "messages", type_="unique")
    op.drop_index("ix_messages_provider_message_id", table_name="messages")
    op.create_unique_constraint("messages_provider_message_id_key", "messages", ["provider_message_id"])
