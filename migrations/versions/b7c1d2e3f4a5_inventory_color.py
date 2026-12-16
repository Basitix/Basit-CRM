"""inventory colour

Revision ID: b7c1d2e3f4a5
Revises: 981ab34b9c46
"""
from alembic import op
import sqlalchemy as sa

revision = "b7c1d2e3f4a5"
down_revision = "981ab34b9c46"  # CONFIRM with `flask db heads` before upgrading; set to the current head
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("inventories", sa.Column("color", sa.String(7), nullable=False, server_default="#2c5aa0"))


def downgrade():
    op.drop_column("inventories", "color")
