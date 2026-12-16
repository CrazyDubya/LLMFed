"""Add game_wrestlers.injury: body part, severity and what the promoter chose.

Revision ID: b3e8d1f5a7c2
Revises: a9c4e2f7d1b8
"""
from alembic import op
import sqlalchemy as sa

revision = "b3e8d1f5a7c2"
down_revision = "a9c4e2f7d1b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("game_wrestlers") as batch:
        batch.add_column(sa.Column("injury", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("game_wrestlers") as batch:
        batch.drop_column("injury")
