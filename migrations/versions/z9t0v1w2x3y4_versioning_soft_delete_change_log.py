"""Add entity versioning, updated_by, soft-delete deleted_at, and append-only change_log table.

Revision ID: z9t0v1w2x3y4
Revises: y8s9u0v1w2x3
Create Date: 2026-12-03
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "z9t0v1w2x3y4"
down_revision = "y8s9u0v1w2x3"
branch_labels = None
depends_on = None


def _has_table(insp, name):
    return name in insp.get_table_names()


def _has_col(insp, table, col):
    return any(c["name"] == col for c in insp.get_columns(table))


def _has_index(insp, table, name):
    return any(ix["name"] == name for ix in insp.get_indexes(table))


def _add_groundwork_cols(insp, table, *, add_updated_at=False, add_deleted_at=True):
    if not _has_col(insp, table, "version"):
        op.add_column(table, sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    if add_updated_at and not _has_col(insp, table, "updated_at"):
        op.add_column(table, sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    if not _has_col(insp, table, "updated_by"):
        op.add_column(table, sa.Column("updated_by", sa.String(12), nullable=True))
    if add_deleted_at and not _has_col(insp, table, "deleted_at"):
        op.add_column(table, sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
        ix_name = f"ix_{table}_deleted_at"
        if not _has_index(insp, table, ix_name):
            op.create_index(ix_name, table, ["deleted_at"])


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)

    _add_groundwork_cols(insp, "central_properties", add_updated_at=False, add_deleted_at=False)
    _add_groundwork_cols(insp, "client_contacts", add_updated_at=True, add_deleted_at=True)
    _add_groundwork_cols(insp, "customer_requirements", add_updated_at=False, add_deleted_at=True)
    _add_groundwork_cols(insp, "viewings", add_updated_at=False, add_deleted_at=True)
    _add_groundwork_cols(insp, "inventories", add_updated_at=False, add_deleted_at=True)
    _add_groundwork_cols(insp, "tasks", add_updated_at=False, add_deleted_at=True)

    if not _has_table(insp, "change_log"):
        op.create_table(
            "change_log",
            sa.Column("id", sa.BigInteger(), primary_key=True),
            sa.Column("entity", sa.String(32), nullable=False),
            sa.Column("entity_id", sa.String(64), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("author_code", sa.String(12), nullable=True),
            sa.Column("author_role", sa.String(12), nullable=True),
            sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("device_id", sa.String(64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("ix_change_log_entity", "change_log", ["entity"])
        op.create_index("ix_change_log_entity_id", "change_log", ["entity_id"])
        op.create_index("ix_change_log_created_at", "change_log", ["created_at"])
        op.create_index("ix_change_log_entity_id_ver", "change_log", ["entity", "entity_id", "version"])

        op.execute("""
            CREATE OR REPLACE FUNCTION change_log_immutable() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'change_log is append-only';
            END;
            $$ LANGUAGE plpgsql;
        """)
        op.execute("""
            DROP TRIGGER IF EXISTS change_log_no_change ON change_log;
            CREATE TRIGGER change_log_no_change
            BEFORE UPDATE OR DELETE ON change_log
            FOR EACH ROW EXECUTE FUNCTION change_log_immutable();
        """)


def downgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if _has_table(insp, "change_log"):
        op.execute("DROP TRIGGER IF EXISTS change_log_no_change ON change_log;")
        op.execute("DROP FUNCTION IF EXISTS change_log_immutable();")
        op.drop_table("change_log")

    for table, drop_updated_at, drop_deleted_at in (
        ("tasks", False, True),
        ("inventories", False, True),
        ("viewings", False, True),
        ("customer_requirements", False, True),
        ("client_contacts", True, True),
        ("central_properties", False, False),
    ):
        if drop_deleted_at and _has_col(insp, table, "deleted_at"):
            ix_name = f"ix_{table}_deleted_at"
            if _has_index(insp, table, ix_name):
                op.drop_index(ix_name, table_name=table)
            op.drop_column(table, "deleted_at")
        if _has_col(insp, table, "updated_by"):
            op.drop_column(table, "updated_by")
        if drop_updated_at and _has_col(insp, table, "updated_at"):
            op.drop_column(table, "updated_at")
        if _has_col(insp, table, "version"):
            op.drop_column(table, "version")
