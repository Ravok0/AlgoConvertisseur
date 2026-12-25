"""Require the app's six-digit verification code for newly created accounts.

Revision ID: 0007_new_account_verification
Revises: 0006_admin_dashboard
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_new_account_verification"
down_revision = "0006_admin_dashboard"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "users" in set(inspector.get_table_names()):
        cols = {c["name"] for c in inspector.get_columns("users")}
        if "verification_required" not in cols:
            op.add_column(
                "users",
                sa.Column("verification_required", sa.Boolean(), nullable=False, server_default=sa.false()),
            )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if "users" in set(inspector.get_table_names()):
        cols = {c["name"] for c in inspector.get_columns("users")}
        if "verification_required" in cols:
            op.drop_column("users", "verification_required")
