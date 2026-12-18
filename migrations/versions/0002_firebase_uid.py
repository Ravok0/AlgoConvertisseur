"""Add Firebase UID to users.

Revision ID: 0002_firebase_uid
Revises: 0001_initial

The initial schema migration currently uses Base.metadata.create_all(), so a
fresh database may already contain this column. Inspect before altering it.
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_firebase_uid"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("users")}
    if "firebase_uid" not in columns:
        op.add_column("users", sa.Column("firebase_uid", sa.String(length=128), nullable=True))
    indexes = {index["name"] for index in inspector.get_indexes("users")}
    if "ix_users_firebase_uid" not in indexes:
        op.create_index("ix_users_firebase_uid", "users", ["firebase_uid"], unique=True)


def downgrade():
    inspector = sa.inspect(op.get_bind())
    indexes = {index["name"] for index in inspector.get_indexes("users")}
    if "ix_users_firebase_uid" in indexes:
        op.drop_index("ix_users_firebase_uid", table_name="users")
    columns = {column["name"] for column in inspector.get_columns("users")}
    if "firebase_uid" in columns:
        op.drop_column("users", "firebase_uid")
