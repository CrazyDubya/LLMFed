"""Promotions choose how their locker room is run.

Revision ID: c9e1a3b5d7f0
Revises: b8d0f2a4c6e9
"""
from alembic import op
import sqlalchemy as sa

revision = "c9e1a3b5d7f0"
down_revision = "b8d0f2a4c6e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("game_federations") as batch:
        batch.add_column(sa.Column("locker_culture", sa.String(12), nullable=False, server_default="balanced"))


def downgrade() -> None:
    with op.batch_alter_table("game_federations") as batch:
        batch.drop_column("locker_culture")
