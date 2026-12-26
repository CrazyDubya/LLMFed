"""What a rewind threw away, to race against.

Revision ID: c2e4a6b8d0f3
Revises: b1d3f5a7c9e2
"""
from alembic import op
import sqlalchemy as sa

revision = "c2e4a6b8d0f3"
down_revision = "b1d3f5a7c9e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ghost_runs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("federation_id", sa.String(), nullable=False),
        sa.Column("started_on", sa.String(10), nullable=False),
        sa.Column("ended_on", sa.String(10), nullable=False),
        sa.Column("weeks", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_ghost_runs_world_id", "ghost_runs", ["world_id"])
    op.create_index("ix_ghost_runs_federation_id", "ghost_runs", ["federation_id"])


def downgrade() -> None:
    op.drop_table("ghost_runs")
