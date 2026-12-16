"""Add central_properties.ad and activity_events.meta columns

Revision ID: v5p6r7s8t9u0
Revises: u4o5q6r7s8t9
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "v5p6r7s8t9u0"
down_revision = "u4o5q6r7s8t9"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    prop_cols = {c["name"] for c in inspector.get_columns("central_properties")}
    if "ad" not in prop_cols:
        op.add_column(
            "central_properties",
            sa.Column("ad", sa.Text(), nullable=False, server_default=""),
        )

    ev_cols = {c["name"] for c in inspector.get_columns("activity_events")}
    if "meta" not in ev_cols:
        op.add_column(
            "activity_events",
            sa.Column(
                "meta",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
        )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    ev_cols = {c["name"] for c in inspector.get_columns("activity_events")}
    if "meta" in ev_cols:
        op.drop_column("activity_events", "meta")

    prop_cols = {c["name"] for c in inspector.get_columns("central_properties")}
    if "ad" in prop_cols:
        op.drop_column("central_properties", "ad")
