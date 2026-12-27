"""Add wrestler_follows: a person's list of wrestlers to hear about.

Revision ID: d3f5a7c9e1b4
Revises: c7e1a3d5f9b2
"""
from alembic import op
import sqlalchemy as sa

revision = "d3f5a7c9e1b4"
down_revision = "c7e1a3d5f9b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wrestler_follows",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("last_state", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("user_id", "wrestler_id", name="uq_wrestler_follow_user_wrestler"),
    )
    op.create_index("ix_wrestler_follows_user_id", "wrestler_follows", ["user_id"])
    op.create_index("ix_wrestler_follows_world_id", "wrestler_follows", ["world_id"])
    op.create_index("ix_wrestler_follows_wrestler_id", "wrestler_follows", ["wrestler_id"])


def downgrade() -> None:
    op.drop_index("ix_wrestler_follows_wrestler_id", table_name="wrestler_follows")
    op.drop_index("ix_wrestler_follows_world_id", table_name="wrestler_follows")
    op.drop_index("ix_wrestler_follows_user_id", table_name="wrestler_follows")
    op.drop_table("wrestler_follows")
