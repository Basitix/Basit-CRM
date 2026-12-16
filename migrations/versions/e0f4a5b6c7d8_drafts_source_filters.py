"""drafts for properties, tasks and announcements; property source

Revision ID: e0f4a5b6c7d8
Revises: d9e3f4a5b6c7
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "e0f4a5b6c7d8"
down_revision = "d9e3f4a5b6c7"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("central_properties", sa.Column("is_incomplete", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("central_properties", sa.Column("source", sa.String(80), nullable=False, server_default=""))
    op.add_column("tasks", sa.Column("is_draft", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("tasks", sa.Column("draft_target", sa.String(12)))
    op.add_column("announcements", sa.Column("status", sa.String(8), nullable=False, server_default="sent"))
    op.add_column("announcements", sa.Column("draft_accounts", JSONB(), nullable=False, server_default="[]"))
    op.execute("UPDATE tasks SET kind = 'task' WHERE kind = 'note'")  # notes became tasks


def downgrade():
    op.drop_column("announcements", "draft_accounts")
    op.drop_column("announcements", "status")
    op.drop_column("tasks", "draft_target")
    op.drop_column("tasks", "is_draft")
    op.drop_column("central_properties", "source")
    op.drop_column("central_properties", "is_incomplete")
