"""Persist the administrator-configurable daily AI credit quota.

Revision ID: 0004_app_settings
Revises: 0003_feedback_messages
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_app_settings"
down_revision = "0003_feedback_messages"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "app_settings" not in inspector.get_table_names():
        op.create_table(
            "app_settings",
            sa.Column("key", sa.String(length=80), primary_key=True),
            sa.Column("value", sa.String(length=500), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    bind = op.get_bind()
    exists = bind.execute(
        sa.text("SELECT 1 FROM app_settings WHERE key = :key"),
        {"key": "daily_credit_limit"},
    ).first()
    if not exists:
        bind.execute(
            sa.text(
                "INSERT INTO app_settings (key, value, updated_at) "
                "VALUES (:key, :value, CURRENT_TIMESTAMP)"
            ),
            {"key": "daily_credit_limit", "value": "10"},
        )


def downgrade():
    # The initial schema migration imports the current models and may already
    # have created app_settings on fresh databases. Never drop that shared
    # table here; remove only the setting introduced by this revision.
    op.execute(
        sa.text("DELETE FROM app_settings WHERE key = :key"),
        {"key": "daily_credit_limit"},
    )
