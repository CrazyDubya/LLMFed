"""Championships remember what they were unified into and what they split from.

Revision ID: e1a3c5d7f9b2
Revises: d0f2b4c6e8a1
"""
from alembic import op
import sqlalchemy as sa

revision = "e1a3c5d7f9b2"
down_revision = "d0f2b4c6e8a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("championships") as batch:
        batch.add_column(sa.Column("unified_into_id", sa.String(), nullable=True))
        batch.add_column(sa.Column("parent_id", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("championships") as batch:
        batch.drop_column("parent_id")
        batch.drop_column("unified_into_id")
