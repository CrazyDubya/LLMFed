"""Long runs of a world's history.

Revision ID: e3f9c5a17d42
Revises: d2e8b4f06c31
"""
from alembic import op
import sqlalchemy as sa

revision = "e3f9c5a17d42"
down_revision = "d2e8b4f06c31"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "era_runs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("from_world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("seats", sa.JSON(), nullable=False),
        sa.Column("began", sa.Integer(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("until", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("stop_on", sa.JSON(), nullable=False),
        sa.Column("loose", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_era_runs_from_world_id", "era_runs", ["from_world_id"])
    op.create_table(
        "era_pages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.String(), sa.ForeignKey("era_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("to_year", sa.Integer(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
    )
    op.create_index("ix_era_pages_run_kind_year", "era_pages", ["run_id", "kind", "year"])
    op.create_table(
        "era_moments",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("run_id", sa.String(), sa.ForeignKey("era_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("is_now", sa.Integer(), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_era_moments_run_id", "era_moments", ["run_id"])


def downgrade() -> None:
    op.drop_table("era_moments")
    op.drop_table("era_pages")
    op.drop_table("era_runs")
