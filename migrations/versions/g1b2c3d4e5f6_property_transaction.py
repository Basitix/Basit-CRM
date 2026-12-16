"""add transaction type to central properties

Revision ID: g1b2c3d4e5f6
Revises: f1a2b3c4d5e6
"""
from alembic import op
import sqlalchemy as sa

revision = "g1b2c3d4e5f6"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("central_properties", sa.Column("transaction", sa.String(length=8), nullable=False, server_default="sale"))


def downgrade():
    op.drop_column("central_properties", "transaction")