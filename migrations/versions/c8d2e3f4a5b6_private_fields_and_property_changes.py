"""private custom fields and property change history

Revision ID: c8d2e3f4a5b6
Revises: b7c1d2e3f4a5
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "c8d2e3f4a5b6"
down_revision = "b7c1d2e3f4a5"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("custom_field_definitions", sa.Column("private", sa.Boolean(), nullable=False, server_default="false"))
    op.create_table("property_changes",
                    sa.Column("id", sa.BigInteger(), primary_key=True),
                    sa.Column("property_code", sa.String(40), nullable=False),
                    sa.Column("actor_code", sa.String(12), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("changes", JSONB(), nullable=False))
    op.create_index("ix_property_changes_property_code", "property_changes", ["property_code"])
    op.create_index("ix_property_changes_created_at", "property_changes", ["created_at"])


def downgrade():
    op.drop_table("property_changes")
    op.drop_column("custom_field_definitions", "private")
