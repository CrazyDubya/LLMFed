"""Add show cancellation.

Revision ID: e713ca167b92
Revises: 3313c01b8b58
"""

from alembic import op
import sqlalchemy as sa


revision = "e713ca167b92"
down_revision = "3313c01b8b58"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shows", sa.Column("is_canceled", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("shows") as batch_op:
        batch_op.drop_column("is_canceled")
