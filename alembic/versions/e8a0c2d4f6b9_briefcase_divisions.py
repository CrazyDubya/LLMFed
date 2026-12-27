"""A briefcase for each division.

Revision ID: e8a0c2d4f6b9
Revises: d7f9b1c3e5a8
"""
from alembic import op
import sqlalchemy as sa

revision = "e8a0c2d4f6b9"
down_revision = "d7f9b1c3e5a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("briefcases") as batch:
        batch.add_column(sa.Column("division", sa.String(10), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("briefcases") as batch:
        batch.drop_column("division")
