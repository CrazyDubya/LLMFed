"""Seasons the franchises play by themselves.

Revision ID: d2e8b4f06c31
Revises: c1f7a3e95b20
"""
from alembic import op
import sqlalchemy as sa

revision = "d2e8b4f06c31"
down_revision = "c1f7a3e95b20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "season_skips",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("proposed_by", sa.String(), nullable=False),
        sa.Column("seasons", sa.Integer(), nullable=False),
        sa.Column("from_date", sa.String(10), nullable=False),
        sa.Column("until_date", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("agreed", sa.JSON(), nullable=False),
        sa.Column("started_with", sa.JSON(), nullable=False),
        sa.Column("chapters", sa.JSON(), nullable=False),
        sa.Column("stop_reason", sa.String(200), nullable=True),
        sa.Column("stop_details", sa.JSON(), nullable=False),
        sa.Column("snapshot_id", sa.String(), nullable=True),
        sa.Column("days_total", sa.Integer(), nullable=False),
        sa.Column("days_done", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_season_skips_world_id", "season_skips", ["world_id"])


def downgrade() -> None:
    op.drop_table("season_skips")
