"""Property commercial terms and customer requirement address

Revision ID: m7h8i9j0k1l2
Revises: l6g7h8i9j0k1
"""
from alembic import op
import sqlalchemy as sa

revision = 'm7h8i9j0k1l2'
down_revision = 'l6g7h8i9j0k1'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('central_properties', sa.Column('price_per_meter', sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column('central_properties', sa.Column('down_payment', sa.Numeric(precision=14, scale=2), nullable=True))
    op.add_column('central_properties', sa.Column('installments_years', sa.Numeric(precision=4, scale=1), nullable=True))
    op.add_column('central_properties', sa.Column('delivery_year', sa.String(length=40), nullable=False, server_default=''))
    op.add_column('customer_requirements', sa.Column('address', sa.String(length=200), nullable=False, server_default=''))


def downgrade():
    op.drop_column('customer_requirements', 'address')
    op.drop_column('central_properties', 'delivery_year')
    op.drop_column('central_properties', 'installments_years')
    op.drop_column('central_properties', 'down_payment')
    op.drop_column('central_properties', 'price_per_meter')
