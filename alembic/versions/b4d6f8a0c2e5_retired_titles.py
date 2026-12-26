"""A retired title remembers the day it was retired.

Revision ID: b4d6f8a0c2e5
Revises: a3c5e7f9b1d4
"""
from alembic import op
import sqlalchemy as sa

revision = "b4d6f8a0c2e5"
down_revision = "a3c5e7f9b1d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("championships") as batch:
        batch.add_column(sa.Column("retired_on", sa.String(10), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("championships") as batch:
        batch.drop_column("retired_on")
