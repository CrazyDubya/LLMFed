"""Wrestler stats gain promo craft progress toward the next charisma point.

Revision ID: b8d0f2a4c6e9
Revises: a7c9e1b3d5f8
"""
from alembic import op
import sqlalchemy as sa

revision = "b8d0f2a4c6e9"
down_revision = "a7c9e1b3d5f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("wrestler_stats") as batch:
        batch.add_column(sa.Column("promo_xp", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("wrestler_stats") as batch:
        batch.drop_column("promo_xp")
