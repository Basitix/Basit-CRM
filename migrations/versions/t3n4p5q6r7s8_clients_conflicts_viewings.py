"""Add client_conflicts, viewings, client notes, and analytics exclusion flags

Revision ID: t3n4p5q6r7s8
Revises: s2m3n4p5q6r7
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "t3n4p5q6r7s8"
down_revision = "s2m3n4p5q6r7"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    cc_cols = {c["name"]: c for c in inspector.get_columns("client_contacts")}
    if "phone" in cc_cols:
        op.alter_column(
            "client_contacts",
            "phone",
            existing_type=sa.String(length=30),
            type_=sa.String(length=64),
            existing_nullable=False,
        )
    if "notes" not in cc_cols:
        op.add_column(
            "client_contacts",
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        )

    msg_cols = {c["name"]: c for c in inspector.get_columns("messages")}
    for col_name in ("sender_phone", "recipient_phone"):
        if col_name in msg_cols:
            op.alter_column(
                "messages",
                col_name,
                existing_type=sa.String(length=30),
                type_=sa.String(length=64),
                existing_nullable=False,
            )

    for tbl in ("conversations", "messages", "property_inquiries"):
        cols = {c["name"] for c in inspector.get_columns(tbl)}
        if "counts_for_analytics" not in cols:
            op.add_column(
                tbl,
                sa.Column("counts_for_analytics", sa.Boolean(), nullable=False, server_default="true"),
            )
        idxs = {idx["name"] for idx in inspector.get_indexes(tbl)}
        ix_name = f"ix_{tbl}_counts_for_analytics"
        if ix_name not in idxs:
            op.create_index(ix_name, tbl, ["counts_for_analytics"], unique=False)

    if "client_conflicts" not in tables:
        op.create_table(
            "client_conflicts",
            sa.Column("id", sa.BigInteger(), nullable=False),
            sa.Column("client_id", sa.BigInteger(), nullable=False),
            sa.Column("contacting_agent_id", sa.BigInteger(), nullable=False),
            sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_alerted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(length=12), nullable=False, server_default="open"),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolved_by_code", sa.String(length=12), nullable=True),
            sa.CheckConstraint("status IN ('open','resolved')", name="ck_client_conflict_status"),
            sa.ForeignKeyConstraint(["client_id"], ["client_contacts.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["contacting_agent_id"], ["user_accounts.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("client_id", "contacting_agent_id", name="uq_client_conflict_pair"),
        )
        op.create_index("ix_client_conflicts_client_id", "client_conflicts", ["client_id"], unique=False)
        op.create_index("ix_client_conflicts_contacting_agent_id", "client_conflicts", ["contacting_agent_id"], unique=False)
        op.create_index("ix_client_conflicts_status", "client_conflicts", ["status"], unique=False)

    if "viewings" not in tables:
        op.create_table(
            "viewings",
            sa.Column("id", sa.BigInteger(), nullable=False),
            sa.Column("client_id", sa.BigInteger(), nullable=False),
            sa.Column("agent_id", sa.BigInteger(), nullable=False),
            sa.Column("created_by", sa.BigInteger(), nullable=True),
            sa.Column("property_id", sa.BigInteger(), nullable=True),
            sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="scheduled"),
            sa.Column("feedback_text", sa.Text(), nullable=False, server_default=""),
            sa.Column("feedback_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("outcome", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("status IN ('scheduled','cancelled','done')", name="ck_viewing_status"),
            sa.ForeignKeyConstraint(["agent_id"], ["user_accounts.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["client_id"], ["client_contacts.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["created_by"], ["user_accounts.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["property_id"], ["central_properties.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_viewings_client_id", "viewings", ["client_id"], unique=False)
        op.create_index("ix_viewings_agent_id", "viewings", ["agent_id"], unique=False)
        op.create_index("ix_viewings_created_by", "viewings", ["created_by"], unique=False)
        op.create_index("ix_viewings_property_id", "viewings", ["property_id"], unique=False)
        op.create_index("ix_viewings_scheduled_at", "viewings", ["scheduled_at"], unique=False)
        op.create_index("ix_viewings_status", "viewings", ["status"], unique=False)
        op.create_index("ix_viewings_agent_scheduled", "viewings", ["agent_id", "scheduled_at"], unique=False)
        op.create_index("ix_viewings_client_scheduled", "viewings", ["client_id", "scheduled_at"], unique=False)

    # Backfill existing multi-agent contacts atomically: oldest conversation wins ownership, others become open conflicts.
    bind.execute(sa.text("""
        WITH ranked_convs AS (
            SELECT
                c.id AS conv_id,
                c.contact_id,
                COALESCE(c.assigned_account_id, n.agent_id, n.default_agent_id) AS eff_agent_id,
                COALESCE((SELECT MIN(m.timestamp) FROM messages m WHERE m.conversation_id = c.id), c.created_at) AS first_ts,
                COALESCE((SELECT MAX(m.timestamp) FROM messages m WHERE m.conversation_id = c.id), c.created_at) AS last_ts,
                GREATEST(1, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id AND m.direction = 'in')) AS msg_cnt,
                ROW_NUMBER() OVER (
                    PARTITION BY c.contact_id
                    ORDER BY COALESCE((SELECT MIN(m.timestamp) FROM messages m WHERE m.conversation_id = c.id), c.created_at) ASC, c.id ASC
                ) AS rn
            FROM conversations c
            LEFT JOIN whatsapp_phone_numbers n ON n.id = c.number_id
            WHERE COALESCE(c.assigned_account_id, n.agent_id, n.default_agent_id) IS NOT NULL
        ),
        winners AS (
            SELECT DISTINCT ON (rc.contact_id)
                rc.contact_id,
                COALESCE(cc.primary_agent_id, rc.eff_agent_id) AS owner_agent_id,
                rc.first_ts
            FROM ranked_convs rc
            JOIN client_contacts cc ON cc.id = rc.contact_id
            ORDER BY rc.contact_id, rc.rn ASC
        )
        UPDATE client_contacts cc
        SET
            primary_agent_id = w.owner_agent_id,
            agent_connected_at = COALESCE(cc.agent_connected_at, w.first_ts),
            connection_source = CASE WHEN cc.connection_source = '' THEN 'whatsapp' ELSE cc.connection_source END
        FROM winners w
        WHERE cc.id = w.contact_id AND cc.primary_agent_id IS NULL
    """))

    bind.execute(sa.text("""
        WITH conflict_convs AS (
            SELECT
                c.id AS conv_id,
                c.contact_id,
                COALESCE(c.assigned_account_id, n.agent_id, n.default_agent_id) AS contacting_agent_id,
                COALESCE((SELECT MIN(m.timestamp) FROM messages m WHERE m.conversation_id = c.id), c.created_at) AS first_seen,
                COALESCE((SELECT MAX(m.timestamp) FROM messages m WHERE m.conversation_id = c.id), c.created_at) AS last_seen,
                GREATEST(1, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id AND m.direction = 'in'))::int AS msg_cnt
            FROM conversations c
            JOIN client_contacts cc ON cc.id = c.contact_id
            LEFT JOIN whatsapp_phone_numbers n ON n.id = c.number_id
            WHERE cc.primary_agent_id IS NOT NULL
              AND COALESCE(c.assigned_account_id, n.agent_id, n.default_agent_id) IS NOT NULL
              AND COALESCE(c.assigned_account_id, n.agent_id, n.default_agent_id) <> cc.primary_agent_id
        ),
        grouped AS (
            SELECT
                contact_id AS client_id,
                contacting_agent_id,
                MIN(first_seen) AS first_seen,
                MAX(last_seen) AS last_seen,
                SUM(msg_cnt)::int AS msg_cnt
            FROM conflict_convs
            GROUP BY contact_id, contacting_agent_id
        )
        INSERT INTO client_conflicts (client_id, contacting_agent_id, first_seen, last_seen, count, status)
        SELECT g.client_id, g.contacting_agent_id, g.first_seen, g.last_seen, g.msg_cnt, 'open'
        FROM grouped g
        ON CONFLICT (client_id, contacting_agent_id) DO UPDATE SET
            first_seen = LEAST(client_conflicts.first_seen, EXCLUDED.first_seen),
            last_seen = GREATEST(client_conflicts.last_seen, EXCLUDED.last_seen),
            count = GREATEST(client_conflicts.count, EXCLUDED.count)
    """))

    bind.execute(sa.text("""
        UPDATE conversations c
        SET counts_for_analytics = FALSE
        WHERE c.id IN (
            SELECT c2.id
            FROM conversations c2
            JOIN client_contacts cc ON cc.id = c2.contact_id
            LEFT JOIN whatsapp_phone_numbers n ON n.id = c2.number_id
            WHERE cc.primary_agent_id IS NOT NULL
              AND COALESCE(c2.assigned_account_id, n.agent_id, n.default_agent_id) IS NOT NULL
              AND COALESCE(c2.assigned_account_id, n.agent_id, n.default_agent_id) <> cc.primary_agent_id
        )
    """))

    bind.execute(sa.text("""
        UPDATE messages m
        SET counts_for_analytics = FALSE
        FROM conversations c
        WHERE m.conversation_id = c.id AND c.counts_for_analytics = FALSE
    """))

    bind.execute(sa.text("""
        UPDATE property_inquiries pi
        SET counts_for_analytics = FALSE
        FROM conversations c
        WHERE pi.conversation_id = c.id AND c.counts_for_analytics = FALSE
    """))


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    for tbl in ("viewings", "client_conflicts"):
        if tbl in tables:
            op.drop_table(tbl)

    for tbl in ("property_inquiries", "messages", "conversations"):
        idxs = {idx["name"] for idx in inspector.get_indexes(tbl)}
        ix_name = f"ix_{tbl}_counts_for_analytics"
        if ix_name in idxs:
            op.drop_index(ix_name, table_name=tbl)
        cols = {c["name"] for c in inspector.get_columns(tbl)}
        if "counts_for_analytics" in cols:
            op.drop_column(tbl, "counts_for_analytics")

    cc_cols = {c["name"] for c in inspector.get_columns("client_contacts")}
    if "notes" in cc_cols:
        op.drop_column("client_contacts", "notes")
