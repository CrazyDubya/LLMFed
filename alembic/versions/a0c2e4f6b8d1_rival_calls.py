"""Rival promoters who ring first.

Revision ID: a0c2e4f6b8d1
Revises: f9b1d3e5a7c0
"""
from alembic import op
import sqlalchemy as sa

revision = "a0c2e4f6b8d1"
down_revision = "f9b1d3e5a7c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rival_calls",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rival_federation_id", sa.String(), sa.ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("player_federation_id", sa.String(), sa.ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("game_date", sa.String(10), nullable=False),
        sa.Column("answer_by", sa.String(10), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("topic", sa.JSON(), nullable=False),
        sa.Column("line", sa.Text(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("answer", sa.String(12), nullable=True),
        sa.Column("answered_on", sa.String(10), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("regard_change", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("closed_on", sa.String(10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_rival_calls_world_id", "rival_calls", ["world_id"])
    op.create_index("ix_rival_calls_player_federation_id", "rival_calls", ["player_federation_id"])


def downgrade() -> None:
    op.drop_table("rival_calls")
