"""notes and task forwarding history

Revision ID: d9e3f4a5b6c7
Revises: c8d2e3f4a5b6
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "d9e3f4a5b6c7"
down_revision = "c8d2e3f4a5b6"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tasks", sa.Column("kind", sa.String(8), nullable=False, server_default="task"))
    op.add_column("tasks", sa.Column("forward_history", JSONB(), nullable=False, server_default="[]"))


def downgrade():
    op.drop_column("tasks", "forward_history")
    op.drop_column("tasks", "kind")
