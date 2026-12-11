"""Add the LLM tape: model answers recorded per seeded game day, for exact replays."""

from alembic import op
import sqlalchemy as sa


revision = "c8d4f2a6e913"
down_revision = "b5c2e8f1a4d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_tape",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("tick", sa.Integer(), nullable=False),
        sa.Column("feature", sa.String(40), nullable=False),
        sa.Column("prompt_key", sa.String(64), nullable=False),
        sa.Column("occurrence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("world_id", "seed", "tick", "prompt_key", "occurrence", name="uq_llm_tape_slot"),
    )
    op.create_index("ix_llm_tape_world_tick", "llm_tape", ["world_id", "tick"])


def downgrade() -> None:
    op.drop_index("ix_llm_tape_world_tick", table_name="llm_tape")
    op.drop_table("llm_tape")
