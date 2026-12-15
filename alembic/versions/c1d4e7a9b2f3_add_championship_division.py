"""add championship division

Revision ID: c1d4e7a9b2f3
Revises: ed2f107c5b8a
"""
from alembic import op
import sqlalchemy as sa

revision = "c1d4e7a9b2f3"
down_revision = "ed2f107c5b8a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("championships", sa.Column("division", sa.String(length=10), nullable=False,
                                             server_default="open"))


def downgrade() -> None:
    with op.batch_alter_table("championships") as batch:
        batch.drop_column("division")
