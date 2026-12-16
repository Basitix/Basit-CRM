"""add an in-progress state for AI approvals

Revision ID: h2c3d4e5f6a7
Revises: g1b2c3d4e5f6
"""
from alembic import op

revision = "h2c3d4e5f6a7"
down_revision = "g1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_decision_status", "ai_response_decisions", type_="check")
    op.create_check_constraint("ck_decision_status", "ai_response_decisions",
                                "status IN ('pending','processing','sent','dismissed')")


def downgrade():
    op.execute("UPDATE ai_response_decisions SET status='pending' WHERE status='processing'")
    op.drop_constraint("ck_decision_status", "ai_response_decisions", type_="check")
    op.create_check_constraint("ck_decision_status", "ai_response_decisions",
                                "status IN ('pending','sent','dismissed')")