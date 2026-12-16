"""Add dream_matches: exhibitions between wrestlers from any of a person's worlds or checkpoints.

Revision ID: e3b8f1a6c2d9
Revises: d7e2a9c4f1b6
"""
from alembic import op
import sqlalchemy as sa

revision = "e3b8f1a6c2d9"
down_revision = "d7e2a9c4f1b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dream_matches",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("game_date", sa.String(10), nullable=True),
        sa.Column("match_type", sa.String(30), nullable=False, server_default="singles"),
        sa.Column("entrants", sa.JSON(), nullable=False),
        sa.Column("winner_keys", sa.JSON(), nullable=False),
        sa.Column("finish_type", sa.String(30), nullable=True),
        sa.Column("finish_description", sa.Text(), nullable=True),
        sa.Column("match_rating", sa.Float(), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("spots", sa.JSON(), nullable=False),
        sa.Column("bout_order", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_dream_matches_world_id", "dream_matches", ["world_id"])
    op.create_index("ix_dream_matches_user_id", "dream_matches", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_dream_matches_user_id", table_name="dream_matches")
    op.drop_index("ix_dream_matches_world_id", table_name="dream_matches")
    op.drop_table("dream_matches")
