"""The booking puzzle of the day: each go somebody has had.

Revision ID: f5b7d9e1a3c6
Revises: e4a6c8d0f2b5
"""
from alembic import op
import sqlalchemy as sa

revision = "f5b7d9e1a3c6"
down_revision = "e4a6c8d0f2b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "puzzle_scores",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("day", sa.String(length=10), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("card", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("user_id", "day", "attempt", name="uq_puzzle_go"),
    )
    op.create_index("ix_puzzle_scores_day", "puzzle_scores", ["day"])


def downgrade() -> None:
    op.drop_index("ix_puzzle_scores_day", table_name="puzzle_scores")
    op.drop_table("puzzle_scores")
