"""Add Firebase UID to users.

Revision ID: 0002_firebase_uid
Revises: 0001_initial
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_firebase_uid"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("firebase_uid", sa.String(length=128), nullable=True))
    op.create_index("ix_users_firebase_uid", "users", ["firebase_uid"], unique=True)


def downgrade():
    op.drop_index("ix_users_firebase_uid", table_name="users")
    op.drop_column("users", "firebase_uid")
