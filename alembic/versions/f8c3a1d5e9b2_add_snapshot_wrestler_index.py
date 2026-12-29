"""Add wrestler_index JSON column to world_snapshots for fast dream match lookups.

Revision ID: f8c3a1d5e9b2
Revises: f8a1c3e5b7d9
"""
from alembic import op
import sqlalchemy as sa

revision = "f8c3a1d5e9b2"
down_revision = "f8a1c3e5b7d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("world_snapshots", sa.Column("wrestler_index", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("world_snapshots") as batch_op:
        batch_op.drop_column("wrestler_index")
