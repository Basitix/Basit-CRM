"""Add agent property assignment tables and seed default presets

Revision ID: w6q7s8t9u0v1
Revises: v5p6r7s8t9u0
"""
from alembic import op
import sqlalchemy as sa

revision = "w6q7s8t9u0v1"
down_revision = "v5p6r7s8t9u0"
branch_labels = None
depends_on = None

DEFAULT_PRESETS = (
    ("Day", "fixed", 86400),
    ("Week", "fixed", 604800),
    ("Month", "fixed", 2592000),
    ("Until next assignment", "until_next", None),
)


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "assignment_presets" not in tables:
        op.create_table(
            "assignment_presets",
            sa.Column("id", sa.BigInteger(), primary_key=True),
            sa.Column("label", sa.String(80), nullable=False),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("duration", sa.Integer(), nullable=True),
            sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("created_by", sa.BigInteger(), sa.ForeignKey("user_accounts.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.CheckConstraint("kind IN ('fixed','until_next')", name="ck_assignment_preset_kind"),
        )

    if "assignment_batches" not in tables:
        op.create_table(
            "assignment_batches",
            sa.Column("id", sa.BigInteger(), primary_key=True),
            sa.Column("name", sa.String(120), nullable=False, server_default=""),
            sa.Column("preset_id", sa.BigInteger(), sa.ForeignKey("assignment_presets.id", ondelete="SET NULL"), nullable=True),
            sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
            sa.Column("created_by", sa.BigInteger(), sa.ForeignKey("user_accounts.id", ondelete="SET NULL"), nullable=True),
            sa.Column("idempotency_key", sa.String(120), nullable=True, unique=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.CheckConstraint("status IN ('active','expired','ended')", name="ck_assignment_batch_status"),
        )
        op.create_index("ix_assignment_batches_status", "assignment_batches", ["status"])
        op.create_index("ix_assignment_batches_created_by", "assignment_batches", ["created_by"])

    if "batch_agents" not in tables:
        op.create_table(
            "batch_agents",
            sa.Column("batch_id", sa.BigInteger(), sa.ForeignKey("assignment_batches.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("agent_id", sa.BigInteger(), sa.ForeignKey("user_accounts.id", ondelete="CASCADE"), primary_key=True),
        )

    if "property_assignments" not in tables:
        op.create_table(
            "property_assignments",
            sa.Column("id", sa.BigInteger(), primary_key=True),
            sa.Column("batch_id", sa.BigInteger(), sa.ForeignKey("assignment_batches.id", ondelete="CASCADE"), nullable=False),
            sa.Column("agent_id", sa.BigInteger(), sa.ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False),
            sa.Column("property_id", sa.BigInteger(), sa.ForeignKey("central_properties.id", ondelete="CASCADE"), nullable=False),
            sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
            sa.Column("notified_expired_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.UniqueConstraint("batch_id", "agent_id", "property_id", name="uq_property_assignment_batch_agent_prop"),
            sa.CheckConstraint("status IN ('active','expired','ended')", name="ck_property_assignment_status"),
        )
        op.create_index("ix_property_assignments_batch_id", "property_assignments", ["batch_id"])
        op.create_index(
            "ix_property_assignments_agent_prop_status_ends",
            "property_assignments",
            ["agent_id", "property_id", "status", "ends_at"],
        )

    # Seed default presets idempotently
    for label, kind, duration in DEFAULT_PRESETS:
        existing = bind.execute(
            sa.text("SELECT id FROM assignment_presets WHERE label = :label AND kind = :kind LIMIT 1"),
            {"label": label, "kind": kind},
        ).fetchone()
        if not existing:
            bind.execute(
                sa.text(
                    "INSERT INTO assignment_presets (label, kind, duration, is_system) "
                    "VALUES (:label, :kind, :duration, true)"
                ),
                {"label": label, "kind": kind, "duration": duration},
            )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    for tbl in ("property_assignments", "batch_agents", "assignment_batches", "assignment_presets"):
        if tbl in tables:
            op.drop_table(tbl)
