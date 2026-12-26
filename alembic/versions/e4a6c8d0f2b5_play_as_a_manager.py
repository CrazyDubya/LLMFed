"""A player can be a manager, and a manager keeps their career.

Revision ID: e4a6c8d0f2b5
Revises: d3f5b7c9e1a4
"""
from alembic import op
import sqlalchemy as sa

revision = "e4a6c8d0f2b5"
down_revision = "d3f5b7c9e1a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("managers", sa.Column("career", sa.JSON(none_as_null=True), nullable=True))
    # Written out so SQLite can add the reference without rebuilding the table (and offline).
    op.execute("ALTER TABLE players ADD COLUMN manager_id VARCHAR REFERENCES managers (id)")


def downgrade() -> None:
    with op.batch_alter_table("players") as batch:
        batch.drop_column("manager_id")
    with op.batch_alter_table("managers") as batch:
        batch.drop_column("career")
