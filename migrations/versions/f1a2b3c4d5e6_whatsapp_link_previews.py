"""cache safe WhatsApp link previews and property references

Revision ID: f1a2b3c4d5e6
Revises: e0f4a5b6c7d8
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "f1a2b3c4d5e6"
down_revision = "e0f4a5b6c7d8"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "link_preview_cache",
        sa.Column("url_hash", sa.String(length=64), primary_key=True),
        sa.Column("url", sa.String(length=2048), nullable=False),
        sa.Column("state", sa.String(length=12), nullable=False, server_default="pending"),
        sa.Column("domain", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("title", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("description", sa.String(length=600), nullable=False, server_default=""),
        sa.Column("image_data", sa.LargeBinary()),
        sa.Column("image_mime", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("property_codes", JSONB(), nullable=False, server_default="[]"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "state IN ('pending','processing','ready','unavailable','failed')",
            name="ck_link_preview_state",
        ),
    )
    op.create_index("ix_link_preview_cache_updated_at", "link_preview_cache", ["updated_at"])


def downgrade():
    op.drop_index("ix_link_preview_cache_updated_at", table_name="link_preview_cache")
    op.drop_table("link_preview_cache")
