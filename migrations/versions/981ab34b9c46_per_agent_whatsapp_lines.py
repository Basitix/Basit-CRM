"""per-agent whatsapp lines

Revision ID: 981ab34b9c46
Revises: a63798978649
Create Date: 2026-10-30 02:14:09.992559

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '981ab34b9c46'
down_revision = 'a63798978649'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("whatsapp_phone_numbers", sa.Column("agent_id", sa.BigInteger(), nullable=True))
    op.add_column("whatsapp_phone_numbers", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key("fk_wa_number_agent", "whatsapp_phone_numbers", "user_accounts", ["agent_id"], ["id"])
    op.create_unique_constraint("uq_wa_number_agent", "whatsapp_phone_numbers", ["agent_id"])  # one line per agent
    op.alter_column("whatsapp_phone_numbers", "phone_number_id", existing_type=sa.String(40), nullable=True)


def downgrade():
    op.execute("DELETE FROM whatsapp_phone_numbers WHERE phone_number_id IS NULL AND id NOT IN (SELECT number_id FROM conversations)")
    op.alter_column("whatsapp_phone_numbers", "phone_number_id", existing_type=sa.String(40), nullable=False)
    op.drop_constraint("uq_wa_number_agent", "whatsapp_phone_numbers", type_="unique")
    op.drop_constraint("fk_wa_number_agent", "whatsapp_phone_numbers", type_="foreignkey")
    op.drop_column("whatsapp_phone_numbers", "verified_at")
    op.drop_column("whatsapp_phone_numbers", "agent_id")
