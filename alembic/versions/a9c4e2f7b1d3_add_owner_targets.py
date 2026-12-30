"""Add owner_targets: the board's quarterly targets for a player-run promotion.

Revision ID: a9c4e2f7b1d3
Revises: e3b8f1a6c2d9
"""
from alembic import op
import sqlalchemy as sa

revision = "a9c4e2f7b1d3"
down_revision = "e3b8f1a6c2d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "owner_targets",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("quarter", sa.String(7), nullable=False),
        sa.Column("starts_on", sa.String(10), nullable=False),
        sa.Column("ends_on", sa.String(10), nullable=False),
        sa.Column("start_budget", sa.Float(), nullable=False, server_default="0"),
        sa.Column("targets", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        sa.Column("results", sa.JSON(), nullable=True),
        sa.Column("reward", sa.Float(), nullable=True),
        sa.Column("verdict", sa.Text(), nullable=True),
        sa.Column("graded_on", sa.String(10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("federation_id", "quarter", name="uq_owner_targets_federation_quarter"),
    )
    op.create_index("ix_owner_targets_world_id", "owner_targets", ["world_id"])
    op.create_index("ix_owner_targets_federation_id", "owner_targets", ["federation_id"])


def downgrade() -> None:
    op.drop_index("ix_owner_targets_federation_id", table_name="owner_targets")
    op.drop_index("ix_owner_targets_world_id", table_name="owner_targets")
    op.drop_table("owner_targets")
