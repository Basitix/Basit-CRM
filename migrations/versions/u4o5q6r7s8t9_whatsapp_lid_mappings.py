"""Add whatsapp_lid_mappings table for persistent per-line LID to phone resolution

Revision ID: u4o5q6r7s8t9
Revises: t3n4p5q6r7s8
"""
from alembic import op
import sqlalchemy as sa

revision = "u4o5q6r7s8t9"
down_revision = "t3n4p5q6r7s8"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "whatsapp_lid_mappings" not in tables:
        op.create_table(
            "whatsapp_lid_mappings",
            sa.Column("id", sa.BigInteger(), nullable=False),
            sa.Column("line_id", sa.BigInteger(), nullable=False),
            sa.Column("agent_id", sa.BigInteger(), nullable=True),
            sa.Column("lid", sa.String(length=64), nullable=False),
            sa.Column("phone", sa.String(length=64), nullable=False),
            sa.Column("source", sa.String(length=32), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["line_id"], ["whatsapp_phone_numbers.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["agent_id"], ["user_accounts.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("line_id", "lid", name="uq_whatsapp_lid_mapping_line_lid"),
        )
        op.create_index("ix_whatsapp_lid_mappings_line_id", "whatsapp_lid_mappings", ["line_id"], unique=False)
        op.create_index("ix_whatsapp_lid_mappings_agent_id", "whatsapp_lid_mappings", ["agent_id"], unique=False)
        op.create_index("ix_whatsapp_lid_mappings_line_phone", "whatsapp_lid_mappings", ["line_id", "phone"], unique=False)


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "whatsapp_lid_mappings" in tables:
        op.drop_index("ix_whatsapp_lid_mappings_line_phone", table_name="whatsapp_lid_mappings")
        op.drop_index("ix_whatsapp_lid_mappings_agent_id", table_name="whatsapp_lid_mappings")
        op.drop_index("ix_whatsapp_lid_mappings_line_id", table_name="whatsapp_lid_mappings")
        op.drop_table("whatsapp_lid_mappings")
