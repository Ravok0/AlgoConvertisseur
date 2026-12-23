"""Create persistent feedback inbox.

Revision ID: 0003_feedback_messages
Revises: 0002_firebase_uid
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_feedback_messages"
down_revision = "0002_firebase_uid"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "feedback_messages" in inspector.get_table_names():
        return
    op.create_table(
        "feedback_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("resolved_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("subject", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False, server_default=""),
        sa.Column("algorithm", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="new"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_feedback_messages_user_id", "feedback_messages", ["user_id"])
    op.create_index("ix_feedback_messages_reason", "feedback_messages", ["reason"])
    op.create_index("ix_feedback_messages_status", "feedback_messages", ["status"])
    op.create_index("ix_feedback_messages_created_at", "feedback_messages", ["created_at"])


def downgrade():
    op.drop_index("ix_feedback_messages_created_at", table_name="feedback_messages")
    op.drop_index("ix_feedback_messages_status", table_name="feedback_messages")
    op.drop_index("ix_feedback_messages_reason", table_name="feedback_messages")
    op.drop_index("ix_feedback_messages_user_id", table_name="feedback_messages")
    op.drop_table("feedback_messages")
