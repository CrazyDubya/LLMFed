"""add match notes (title prestige moves, crowd reads)

Revision ID: e4a7c2d9b1f3
Revises: d8f3b5c1e7a2
"""
from alembic import op
import sqlalchemy as sa

revision = "e4a7c2d9b1f3"
down_revision = "d8f3b5c1e7a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("matches") as batch:
        batch.add_column(sa.Column("notes", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("matches") as batch:
        batch.drop_column("notes")
