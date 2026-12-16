"""add per-recipient announcement dismissal

Revision ID: i3d4e5f6a7b8
Revises: h2c3d4e5f6a7
"""
from alembic import op
import sqlalchemy as sa

revision = "i3d4e5f6a7b8"
down_revision = "h2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("announcement_recipients", sa.Column("cleared_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("announcement_recipients", "cleared_at")