"""Add account username and password change approval requests

Revision ID: b1c2d3e4f5g6
Revises: a0u1w2x3y4z5
"""

from alembic import op
import sqlalchemy as sa

revision = "b1c2d3e4f5g6"
down_revision = "a0u1w2x3y4z5"
branch_labels = None
dependencies = None


def upgrade():
    op.create_table(
        "account_change_requests",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("account_id", sa.BigInteger(), sa.ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("change_type", sa.String(length=16), nullable=False),
        sa.Column("old_value", sa.String(length=64), nullable=True),
        sa.Column("new_value", sa.String(length=64), nullable=True),
        sa.Column("proposed_password_hash", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="pending"),
        sa.Column("requested_by_code", sa.String(length=12), nullable=False),
        sa.Column("reviewed_by_code", sa.String(length=12), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("change_type IN ('username','password')", name="ck_account_change_type"),
        sa.CheckConstraint("status IN ('pending','approved','rejected')", name="ck_account_change_status"),
    )
    op.create_index("ix_account_change_requests_account_id", "account_change_requests", ["account_id"])
    op.create_index("ix_account_change_requests_status", "account_change_requests", ["status"])
    op.create_index(
        "uq_pending_account_change",
        "account_change_requests",
        ["account_id", "change_type"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )


def downgrade():
    op.drop_index("uq_pending_account_change", table_name="account_change_requests")
    op.drop_index("ix_account_change_requests_status", table_name="account_change_requests")
    op.drop_index("ix_account_change_requests_account_id", table_name="account_change_requests")
    op.drop_table("account_change_requests")
