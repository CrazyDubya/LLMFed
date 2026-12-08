"""Add character memory: a wrestler's compacted months and years."""

from alembic import op
import sqlalchemy as sa


revision = "c5d18e2a7f34"
down_revision = "a4c7e2f19b83"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wrestler_memories",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=True),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=True),
        sa.Column("tier", sa.Integer(), nullable=False),
        sa.Column("period_start", sa.String(10), nullable=False),
        sa.Column("period_end", sa.String(10), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("salient", sa.JSON(), nullable=True),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("created_date", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("wrestler_id", "tier", "period_start", name="uq_wrestler_memory_period"),
    )
    op.create_index("ix_wrestler_memories_world_id", "wrestler_memories", ["world_id"])
    op.create_index("ix_wrestler_memories_wrestler_id", "wrestler_memories", ["wrestler_id"])
    op.create_index("ix_wrestler_memories_federation_id", "wrestler_memories", ["federation_id"])


def downgrade() -> None:
    op.drop_table("wrestler_memories")
