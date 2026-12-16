"""Intelligent property search engine indexes and AI pending progress tracking

Revision ID: k5f6a7b8c9d0
Revises: j4e5f6a7b8c9
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "k5f6a7b8c9d0"
down_revision = "j4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade():
    # 1. AI Processing Run progress & estimation columns
    op.add_column("ai_processing_runs", sa.Column("current_stage", sa.String(30), nullable=False, server_default="pending"))
    op.add_column("ai_processing_runs", sa.Column("estimated_remaining_seconds", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("ai_processing_runs", sa.Column("stage_metadata", JSONB(), nullable=False, server_default="{}"))

    # 2. Performance Indexes for large inventories (10k, 50k, 100k, 500k+)
    op.create_index(
        "ix_central_properties_ai_search_base",
        "central_properties",
        ["status", "ai_enabled", "availability"],
        postgresql_where=sa.text("status = 'published' AND ai_enabled = true AND availability = 'available'")
    )
    op.create_index("ix_central_properties_price", "central_properties", ["price"])
    op.create_index("ix_central_properties_city", "central_properties", ["city"])
    op.create_index("ix_central_properties_property_type", "central_properties", ["property_type"])
    op.create_index("ix_central_properties_transaction", "central_properties", ["transaction"])
    op.create_index("ix_central_properties_bedrooms", "central_properties", ["bedrooms"])
    op.create_index("ix_central_properties_bathrooms", "central_properties", ["bathrooms"])
    op.create_index("ix_central_properties_area", "central_properties", ["area"])
    op.create_index("ix_central_properties_created_at", "central_properties", ["created_at"])
    op.create_index("ix_property_access_account_prop", "property_access", ["account_id", "property_id"])


def downgrade():
    op.drop_index("ix_property_access_account_prop", table_name="property_access")
    op.drop_index("ix_central_properties_created_at", table_name="central_properties")
    op.drop_index("ix_central_properties_area", table_name="central_properties")
    op.drop_index("ix_central_properties_bathrooms", table_name="central_properties")
    op.drop_index("ix_central_properties_bedrooms", table_name="central_properties")
    op.drop_index("ix_central_properties_transaction", table_name="central_properties")
    op.drop_index("ix_central_properties_property_type", table_name="central_properties")
    op.drop_index("ix_central_properties_city", table_name="central_properties")
    op.drop_index("ix_central_properties_price", table_name="central_properties")
    op.drop_index("ix_central_properties_ai_search_base", table_name="central_properties")

    op.drop_column("ai_processing_runs", "stage_metadata")
    op.drop_column("ai_processing_runs", "estimated_remaining_seconds")
    op.drop_column("ai_processing_runs", "current_stage")
