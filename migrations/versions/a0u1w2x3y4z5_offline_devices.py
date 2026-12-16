"""Add offline_devices table for owner offline device registry and remote wipe revocation.

Revision ID: a0u1w2x3y4z5
Revises: z9t0v1w2x3y4
Create Date: 2026-12-03 10:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = "a0u1w2x3y4z5"
down_revision = "z9t0v1w2x3y4"
branch_labels = None
depends_on = None


def _table_exists(bind, name):
    return sa.inspect(bind).has_table(name)


def upgrade():
    bind = op.get_bind()
    if not _table_exists(bind, "offline_devices"):
        op.create_table(
            "offline_devices",
            sa.Column("id", sa.BigInteger(), primary_key=True),
            sa.Column(
                "user_id",
                sa.BigInteger(),
                sa.ForeignKey("user_accounts.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("device_id", sa.String(64), nullable=False),
            sa.Column("label", sa.String(120), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("user_id", "device_id", name="uq_offline_device_user_dev"),
        )
        op.create_index("ix_offline_devices_user_id", "offline_devices", ["user_id"])
        op.create_index("ix_offline_devices_revoked_at", "offline_devices", ["revoked_at"])


def downgrade():
    bind = op.get_bind()
    if _table_exists(bind, "offline_devices"):
        op.drop_table("offline_devices")
