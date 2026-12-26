"""A promoter's answer to a life event.

Revision ID: c6e8a0b2d4f7
Revises: b4d6f8a0c2e5
"""
from alembic import op
import sqlalchemy as sa

revision = "c6e8a0b2d4f7"
down_revision = "b4d6f8a0c2e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("life_events") as batch:
        batch.add_column(sa.Column("response", sa.String(20), nullable=True))
        batch.add_column(sa.Column("responded_on", sa.String(10), nullable=True))
        batch.add_column(sa.Column("outcome", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("life_events") as batch:
        batch.drop_column("outcome")
        batch.drop_column("responded_on")
        batch.drop_column("response")
