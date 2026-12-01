"""Add game_federations.fan_base_snapshot.

Revision ID: 60474ac821e6
Revises: f3a8c2d91045
"""

from alembic import context, op
import sqlalchemy as sa


revision = "60474ac821e6"
down_revision = "f3a8c2d91045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if context.is_offline_mode() or not any(
        column["name"] == "fan_base_snapshot"
        for column in sa.inspect(op.get_bind()).get_columns("game_federations")
    ):
        op.add_column("game_federations", sa.Column("fan_base_snapshot", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("game_federations") as batch_op:
        batch_op.drop_column("fan_base_snapshot")
