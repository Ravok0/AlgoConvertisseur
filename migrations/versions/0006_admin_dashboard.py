"""Add persistent moderation, presence, translation and admin workflow fields.

Revision ID: 0006_admin_dashboard
Revises: 0005_error_logs
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_admin_dashboard"
down_revision = "0005_error_logs"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "users" in tables:
        cols = {c["name"] for c in inspector.get_columns("users")}
        if "last_seen_at" not in cols:
            op.add_column("users", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))
        if "translation_count" not in cols:
            op.add_column("users", sa.Column("translation_count", sa.Integer(), nullable=False, server_default="0"))
        if "ban_reason" not in cols:
            op.add_column("users", sa.Column("ban_reason", sa.String(length=500), nullable=True))
        if "banned_until" not in cols:
            op.add_column("users", sa.Column("banned_until", sa.DateTime(timezone=True), nullable=True))
        if "ix_users_last_seen_at" not in {i["name"] for i in inspector.get_indexes("users")}:
            op.create_index("ix_users_last_seen_at", "users", ["last_seen_at"])
    if "user_examples" in tables and "is_public" not in {c["name"] for c in inspector.get_columns("user_examples")}:
        op.add_column("user_examples", sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.false()))
    if "feedback_messages" in tables:
        cols = {c["name"] for c in inspector.get_columns("feedback_messages")}
        if "admin_reply" not in cols:
            op.add_column("feedback_messages", sa.Column("admin_reply", sa.Text(), nullable=True))
        if "replied_at" not in cols:
            op.add_column("feedback_messages", sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True))
    if "error_logs" in tables and "resolved_at" not in {c["name"] for c in inspector.get_columns("error_logs")}:
        op.add_column("error_logs", sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "error_logs" in tables and "resolved_at" in {c["name"] for c in inspector.get_columns("error_logs")}:
        op.drop_column("error_logs", "resolved_at")
    if "feedback_messages" in tables:
        cols = {c["name"] for c in inspector.get_columns("feedback_messages")}
        if "replied_at" in cols:
            op.drop_column("feedback_messages", "replied_at")
        if "admin_reply" in cols:
            op.drop_column("feedback_messages", "admin_reply")
    if "user_examples" in tables and "is_public" in {c["name"] for c in inspector.get_columns("user_examples")}:
        op.drop_column("user_examples", "is_public")
    if "users" in tables:
        cols = {c["name"] for c in inspector.get_columns("users")}
        if "ix_users_last_seen_at" in {i["name"] for i in inspector.get_indexes("users")}:
            op.drop_index("ix_users_last_seen_at", table_name="users")
        for name in ("banned_until", "ban_reason", "translation_count", "last_seen_at"):
            if name in cols:
                op.drop_column("users", name)
