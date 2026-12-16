"""Add user_accounts.perm_version and messages.has_phone / scanner_version for offline snapshots.

Revision ID: y8s9u0v1w2x3
Revises: x7r8t9u0v1w2
Create Date: 2026-12-03
"""
from alembic import op
import sqlalchemy as sa


revision = "y8s9u0v1w2x3"
down_revision = "x7r8t9u0v1w2"
branch_labels = None
depends_on = None


def _has_col(inspector, table, col):
    return any(c["name"] == col for c in inspector.get_columns(table))


def _has_index(inspector, table, name):
    return any(ix["name"] == name for ix in inspector.get_indexes(table))


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not _has_col(insp, "user_accounts", "perm_version"):
        op.add_column(
            "user_accounts",
            sa.Column("perm_version", sa.Integer(), nullable=False, server_default="1"),
        )

    if not _has_col(insp, "messages", "has_phone"):
        op.add_column(
            "messages",
            sa.Column("has_phone", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if not _has_col(insp, "messages", "scanner_version"):
        op.add_column(
            "messages",
            sa.Column("scanner_version", sa.Integer(), nullable=False, server_default="0"),
        )

    if not _has_index(insp, "messages", "ix_messages_has_phone"):
        op.create_index("ix_messages_has_phone", "messages", ["has_phone"])
    if not _has_index(insp, "messages", "ix_messages_scanner_version"):
        op.create_index("ix_messages_scanner_version", "messages", ["scanner_version"])


def downgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if _has_index(insp, "messages", "ix_messages_scanner_version"):
        op.drop_index("ix_messages_scanner_version", table_name="messages")
    if _has_index(insp, "messages", "ix_messages_has_phone"):
        op.drop_index("ix_messages_has_phone", table_name="messages")
    if _has_col(insp, "messages", "scanner_version"):
        op.drop_column("messages", "scanner_version")
    if _has_col(insp, "messages", "has_phone"):
        op.drop_column("messages", "has_phone")
    if _has_col(insp, "user_accounts", "perm_version"):
        op.drop_column("user_accounts", "perm_version")
