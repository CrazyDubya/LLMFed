"""A world's group chat channel, connected by its host.

Revision ID: a6c8e0f2b4d7
Revises: f5b7d9e1a3c6
"""
from alembic import op
import sqlalchemy as sa

revision = "a6c8e0f2b4d7"
down_revision = "f5b7d9e1a3c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_channels",
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("url", sa.String(length=300), nullable=False),
        sa.Column("kinds", sa.JSON(), nullable=False),
        sa.Column("posted", sa.JSON(), nullable=False),
        sa.Column("last_deadline", sa.String(length=40), nullable=True),
        sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stopped", sa.Text(), nullable=True),
        sa.Column("connected_by", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("chat_channels")
