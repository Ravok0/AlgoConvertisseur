"""Persist sanitized server-side errors for the owner dashboard.

Revision ID: 0005_error_logs
Revises: 0004_app_settings
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_error_logs"
down_revision = "0004_app_settings"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "error_logs" not in inspector.get_table_names():
        op.create_table(
            "error_logs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("method", sa.String(length=10), nullable=False),
            sa.Column("path", sa.String(length=500), nullable=False),
            sa.Column("status_code", sa.Integer(), nullable=False),
            sa.Column("error_type", sa.String(length=120), nullable=False),
            sa.Column("message", sa.String(length=500), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_error_logs_status_code", "error_logs", ["status_code"])
        op.create_index("ix_error_logs_created_at", "error_logs", ["created_at"])


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if "error_logs" in inspector.get_table_names():
        op.drop_index("ix_error_logs_created_at", table_name="error_logs")
        op.drop_index("ix_error_logs_status_code", table_name="error_logs")
        op.drop_table("error_logs")
