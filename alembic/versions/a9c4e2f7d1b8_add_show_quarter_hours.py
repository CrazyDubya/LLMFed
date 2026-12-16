"""Add shows.quarter_hours: viewers segment by segment on a TV show.

Revision ID: a9c4e2f7d1b8
Revises: f1b6d3a8c2e5
"""
from alembic import op
import sqlalchemy as sa

revision = "a9c4e2f7d1b8"
down_revision = "f1b6d3a8c2e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("shows") as batch:
        batch.add_column(sa.Column("quarter_hours", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("shows") as batch:
        batch.drop_column("quarter_hours")
