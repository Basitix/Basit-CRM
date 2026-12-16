"""Customer requirements and change history schema

Revision ID: l6g7h8i9j0k1
Revises: k5f6a7b8c9d0
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'l6g7h8i9j0k1'
down_revision = 'k5f6a7b8c9d0'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'customer_requirements',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('contact_id', sa.BigInteger(), nullable=False),
        sa.Column('property_type', sa.String(length=40), nullable=False, server_default=''),
        sa.Column('governorate', sa.String(length=80), nullable=False, server_default=''),
        sa.Column('city', sa.String(length=80), nullable=False, server_default=''),
        sa.Column('districts', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('budget_min', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('budget_max', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('budget_target', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('currency', sa.String(length=3), nullable=False, server_default='EGP'),
        sa.Column('area_min', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('area_max', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('area_target', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('bedrooms', sa.Integer(), nullable=True),
        sa.Column('bathrooms', sa.Integer(), nullable=True),
        sa.Column('payment_preference', sa.String(length=20), nullable=False, server_default='any'),
        sa.Column('intent', sa.String(length=10), nullable=False, server_default='buy'),
        sa.Column('purpose', sa.String(length=20), nullable=False, server_default='residential'),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='unverified'),
        sa.Column('notes', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_by_code', sa.String(length=12), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.CheckConstraint("status IN ('confirmed','unverified','closed','fulfilled')", name='ck_requirement_status'),
        sa.CheckConstraint("intent IN ('buy','rent')", name='ck_requirement_intent'),
        sa.CheckConstraint("purpose IN ('residential','investment','commercial')", name='ck_requirement_purpose'),
        sa.ForeignKeyConstraint(['contact_id'], ['client_contacts.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_customer_requirements_contact_id', 'customer_requirements', ['contact_id'])
    op.create_index('ix_customer_requirements_city', 'customer_requirements', ['city'])
    op.create_index('ix_customer_requirements_property_type', 'customer_requirements', ['property_type'])
    op.create_index('ix_customer_requirements_budget_max', 'customer_requirements', ['budget_max'])
    op.create_index('ix_customer_requirements_status', 'customer_requirements', ['status'])

    op.create_table(
        'requirement_changes',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('requirement_id', sa.BigInteger(), nullable=False),
        sa.Column('actor_code', sa.String(length=12), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('changes', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('notes', sa.String(length=300), nullable=False, server_default=''),
        sa.ForeignKeyConstraint(['requirement_id'], ['customer_requirements.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_requirement_changes_requirement_id', 'requirement_changes', ['requirement_id'])


def downgrade():
    op.drop_table('requirement_changes')
    op.drop_table('customer_requirements')
