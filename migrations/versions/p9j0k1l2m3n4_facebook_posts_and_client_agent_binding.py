"""Add facebook_posts table and permanent client-to-agent connection columns

Revision ID: p9j0k1l2m3n4
Revises: n8i9j0k1l2m3
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "p9j0k1l2m3n4"
down_revision = "n8i9j0k1l2m3"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    contact_cols = {c["name"] for c in inspector.get_columns("client_contacts")}
    if "primary_agent_id" not in contact_cols:
        op.add_column("client_contacts", sa.Column("primary_agent_id", sa.BigInteger(), nullable=True))
    if "agent_connected_at" not in contact_cols:
        op.add_column("client_contacts", sa.Column("agent_connected_at", sa.DateTime(timezone=True), nullable=True))
    if "connection_source" not in contact_cols:
        op.add_column("client_contacts", sa.Column("connection_source", sa.String(length=32), nullable=False, server_default=""))

    existing_contact_fks = {
        tuple(fk.get("constrained_columns") or [])
        for fk in inspector.get_foreign_keys("client_contacts")
    }
    if ("primary_agent_id",) not in existing_contact_fks:
        op.create_foreign_key(
            "fk_client_contacts_primary_agent_id",
            "client_contacts",
            "user_accounts",
            ["primary_agent_id"],
            ["id"],
            ondelete="SET NULL",
        )
    existing_contact_idx = {idx["name"] for idx in inspector.get_indexes("client_contacts")}
    if "ix_client_contacts_primary_agent_id" not in existing_contact_idx:
        op.create_index("ix_client_contacts_primary_agent_id", "client_contacts", ["primary_agent_id"])

    if "facebook_posts" not in existing_tables:
        op.create_table(
            "facebook_posts",
            sa.Column("post_id", sa.String(length=80), nullable=False),
            sa.Column("property_ref_id", sa.String(length=64), nullable=True),
            sa.Column("attributed_agent_id", sa.BigInteger(), nullable=True),
            sa.Column("raw_post_text", sa.Text(), nullable=False, server_default=""),
            sa.Column("thumbnail_url", sa.Text(), nullable=False, server_default=""),
            sa.Column("engagement_score", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_scraped_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("post_url", sa.String(length=2048), nullable=False, server_default=""),
            sa.Column("url_hash", sa.String(length=64), nullable=False, server_default=""),
            sa.Column("gallery_urls", pg.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
            sa.ForeignKeyConstraint(["attributed_agent_id"], ["user_accounts.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("post_id"),
        )
        op.create_index("ix_facebook_posts_property_ref_id", "facebook_posts", ["property_ref_id"])
        op.create_index("ix_facebook_posts_attributed_agent_id", "facebook_posts", ["attributed_agent_id"])
        op.create_index("ix_facebook_posts_last_scraped_at", "facebook_posts", ["last_scraped_at"])
        op.create_index("ix_facebook_posts_post_url", "facebook_posts", ["post_url"])
        op.create_index("ix_facebook_posts_url_hash", "facebook_posts", ["url_hash"])


def downgrade():
    op.drop_index("ix_facebook_posts_url_hash", table_name="facebook_posts")
    op.drop_index("ix_facebook_posts_post_url", table_name="facebook_posts")
    op.drop_index("ix_facebook_posts_last_scraped_at", table_name="facebook_posts")
    op.drop_index("ix_facebook_posts_attributed_agent_id", table_name="facebook_posts")
    op.drop_index("ix_facebook_posts_property_ref_id", table_name="facebook_posts")
    op.drop_table("facebook_posts")

    op.drop_index("ix_client_contacts_primary_agent_id", table_name="client_contacts")
    op.drop_constraint("fk_client_contacts_primary_agent_id", "client_contacts", type_="foreignkey")
    op.drop_column("client_contacts", "connection_source")
    op.drop_column("client_contacts", "agent_connected_at")
    op.drop_column("client_contacts", "primary_agent_id")
