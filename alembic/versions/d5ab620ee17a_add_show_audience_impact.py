"""Store audience impact per completed show.

Revision ID: d5ab620ee17a
Revises: f06b2d4a761c, f3a8c2d91045
"""

from alembic import context, op
import sqlalchemy as sa


revision = "d5ab620ee17a"
down_revision = ("f06b2d4a761c", "f3a8c2d91045")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shows", sa.Column("audience_impact", sa.JSON(none_as_null=True), nullable=True))
    if context.is_offline_mode() or not any(
        column["name"] == "fan_base_snapshot"
        for column in sa.inspect(op.get_bind()).get_columns("game_federations")
    ):
        op.add_column("game_federations", sa.Column("fan_base_snapshot", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("shows") as batch_op:
        batch_op.drop_column("audience_impact")
