"""Add client_contacts avatar storage and cleanup metadata columns

Revision ID: r1l2m3n4p5q6
Revises: q0k1l2m3n4p5
"""
from alembic import op
import sqlalchemy as sa

revision = "r1l2m3n4p5q6"
down_revision = "q0k1l2m3n4p5"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {c["name"] for c in inspector.get_columns("client_contacts")}

    if "avatar_stored_name" not in existing_cols:
        op.add_column("client_contacts", sa.Column("avatar_stored_name", sa.String(length=120), nullable=False, server_default=""))
    if "avatar_mime" not in existing_cols:
        op.add_column("client_contacts", sa.Column("avatar_mime", sa.String(length=60), nullable=False, server_default=""))
    if "avatar_source_url" not in existing_cols:
        op.add_column("client_contacts", sa.Column("avatar_source_url", sa.String(length=2048), nullable=False, server_default=""))
    if "avatar_updated_at" not in existing_cols:
        op.add_column("client_contacts", sa.Column("avatar_updated_at", sa.DateTime(timezone=True), nullable=True))
    if "avatar_checked_at" not in existing_cols:
        op.add_column("client_contacts", sa.Column("avatar_checked_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {c["name"] for c in inspector.get_columns("client_contacts")}

    for col in ("avatar_checked_at", "avatar_updated_at", "avatar_source_url", "avatar_mime", "avatar_stored_name"):
        if col in existing_cols:
            op.drop_column("client_contacts", col)
