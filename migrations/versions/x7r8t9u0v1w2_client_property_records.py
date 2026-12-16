"""Add append-only client_property_records table for assigned reach analytics

Revision ID: x7r8t9u0v1w2
Revises: w6q7s8t9u0v1
"""
from alembic import op
import sqlalchemy as sa

revision = "x7r8t9u0v1w2"
down_revision = "w6q7s8t9u0v1"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "client_property_records" not in tables:
        op.create_table(
            "client_property_records",
            sa.Column("id", sa.BigInteger(), primary_key=True),
            sa.Column("client_id", sa.BigInteger(), nullable=False),
            sa.Column("property_id", sa.BigInteger(), nullable=False),
            sa.Column("agent_id", sa.BigInteger(), nullable=False),
            sa.Column("message_id", sa.BigInteger(), nullable=True),
            sa.Column("channel", sa.String(32), nullable=False, server_default="whatsapp"),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("batch_id", sa.BigInteger(), nullable=True),
            sa.Column("was_assigned", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("client_name_snapshot", sa.String(160), nullable=False, server_default=""),
            sa.Column("property_code_snapshot", sa.String(64), nullable=False, server_default=""),
            sa.Column("property_title_snapshot", sa.String(200), nullable=False, server_default=""),
            sa.Column("batch_name_snapshot", sa.String(120), nullable=False, server_default=""),
            sa.Column("backfilled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.UniqueConstraint(
                "client_id", "property_id", "agent_id", "message_id",
                name="uq_cpr_client_prop_agent_msg",
            ),
        )

    existing_indexes = {idx["name"] for idx in inspector.get_indexes("client_property_records")}
    if "ix_cpr_batch_occurred" not in existing_indexes:
        op.create_index("ix_cpr_batch_occurred", "client_property_records", ["batch_id", "occurred_at"])
    if "ix_cpr_agent_occurred" not in existing_indexes:
        op.create_index("ix_cpr_agent_occurred", "client_property_records", ["agent_id", "occurred_at"])
    if "ix_cpr_property_occurred" not in existing_indexes:
        op.create_index("ix_cpr_property_occurred", "client_property_records", ["property_id", "occurred_at"])


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "client_property_records" in set(inspector.get_table_names()):
        op.drop_table("client_property_records")
