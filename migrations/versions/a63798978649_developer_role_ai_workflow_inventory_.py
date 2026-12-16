"""developer role, ai workflow, inventory fields, secrets

Revision ID: a63798978649
Revises: 64ac9dda3345
Create Date: 2026-10-29 03:06:23.280671

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a63798978649'
down_revision = '64ac9dda3345'
branch_labels = None
depends_on = None


def upgrade():
    import sqlalchemy.dialects.postgresql as pg
    # developer role (single account)
    op.drop_constraint("ck_user_role", "user_accounts", type_="check")
    op.create_check_constraint("ck_user_role", "user_accounts", "role IN ('owner','agent','developer')")
    op.create_index("uq_single_developer", "user_accounts", ["role"], unique=True, postgresql_where=sa.text("role = 'developer'"))
    # developer announcements
    op.drop_constraint("ck_announcement_audience", "announcements", type_="check")
    op.create_check_constraint("ck_announcement_audience", "announcements", "audience IN ('all','selected','developer')")
    # typed custom-field values on inventory entries
    op.add_column("inventory_entries", sa.Column("custom", pg.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"))
    op.alter_column("inventory_entries", "custom", server_default=None)
    # AI workflow
    op.add_column("ai_processing_runs", sa.Column("first_started_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_ai_processing_runs_first_started_at", "ai_processing_runs", ["first_started_at"])
    for col, default in (("explanation", "''"), ("classification", "''"), ("language", "''"), ("mode", "'approval'")):
        size = {"explanation": 400, "classification": 20, "language": 5, "mode": 10}[col]
        op.add_column("ai_response_decisions", sa.Column(col, sa.String(size), nullable=False, server_default=sa.text(default)))
        op.alter_column("ai_response_decisions", col, server_default=None)
    op.drop_constraint("ck_decision_kind", "ai_response_decisions", type_="check")
    op.create_check_constraint("ck_decision_kind", "ai_response_decisions", "decision IN ('auto_send','approval','escalate','no_action')")
    # encrypted credentials entered in the app
    op.create_table("app_secrets",
        sa.Column("name", sa.String(60), primary_key=True),
        sa.Column("ciphertext", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table("app_secrets")
    op.drop_constraint("ck_decision_kind", "ai_response_decisions", type_="check")
    op.execute("UPDATE ai_response_decisions SET decision='escalate' WHERE decision NOT IN ('auto_send','escalate')")
    op.create_check_constraint("ck_decision_kind", "ai_response_decisions", "decision IN ('auto_send','escalate')")
    for col in ("mode", "language", "classification", "explanation"):
        op.drop_column("ai_response_decisions", col)
    op.drop_index("ix_ai_processing_runs_first_started_at", table_name="ai_processing_runs")
    op.drop_column("ai_processing_runs", "first_started_at")
    op.drop_column("inventory_entries", "custom")
    op.drop_constraint("ck_announcement_audience", "announcements", type_="check")
    op.execute("DELETE FROM announcement_recipients WHERE announcement_id IN (SELECT id FROM announcements WHERE audience='developer')")
    op.execute("DELETE FROM announcements WHERE audience='developer'")
    op.create_check_constraint("ck_announcement_audience", "announcements", "audience IN ('all','selected')")
    op.drop_index("uq_single_developer", table_name="user_accounts")
    op.drop_constraint("ck_user_role", "user_accounts", type_="check")
    op.create_check_constraint("ck_user_role", "user_accounts", "role IN ('owner','agent')")
