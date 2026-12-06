"""Add world_snapshots table for durable named checkpoints.

Revision ID: f3a8c2d91045
Revises: e713ca167b92
"""

from alembic import op
import sqlalchemy as sa


revision = "f3a8c2d91045"
down_revision = "e713ca167b92"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Databases upgraded through the chained graph may already have this schema.
    op.create_table(
        "world_snapshots",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("world_id", sa.String(), nullable=False),
        sa.Column("created_by_user_id", sa.String(), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("snapshot_type", sa.String(length=30), nullable=False, server_default="manual"),
        sa.Column("world_name", sa.String(length=100), nullable=False, server_default=""),
        sa.Column("game_date", sa.String(length=10), nullable=False, server_default=""),
        sa.Column("tick", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("table_counts", sa.JSON(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["world_id"], ["worlds.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.create_index(
        "ix_world_snapshots_world_id",
        "world_snapshots",
        ["world_id"],
        if_not_exists=True,
    )
    op.create_index(
        "ix_world_snapshots_created_by_user_id",
        "world_snapshots",
        ["created_by_user_id"],
        if_not_exists=True,
    )
    op.create_index(
        "ix_world_snapshots_created_at",
        "world_snapshots",
        ["created_at"],
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("ix_world_snapshots_created_at", table_name="world_snapshots")
    op.drop_index("ix_world_snapshots_created_by_user_id", table_name="world_snapshots")
    op.drop_index("ix_world_snapshots_world_id", table_name="world_snapshots")
    op.drop_table("world_snapshots")
