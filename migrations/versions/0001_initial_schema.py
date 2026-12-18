"""Create the initial V2 account and user-data schema."""

from alembic import op

from v2_backend.database import Base
from v2_backend import models  # noqa: F401

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    Base.metadata.create_all(bind=op.get_bind())


def downgrade():
    Base.metadata.drop_all(bind=op.get_bind())
