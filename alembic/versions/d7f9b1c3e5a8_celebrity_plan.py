"""A celebrity who trains for a match.

Revision ID: d7f9b1c3e5a8
Revises: c6e8a0b2d4f7
"""
from alembic import op
import sqlalchemy as sa

revision = "d7f9b1c3e5a8"
down_revision = "c6e8a0b2d4f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("celebrity_appearances") as batch:
        batch.add_column(sa.Column("plan", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("celebrity_appearances") as batch:
        batch.drop_column("plan")
