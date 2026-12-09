"""Add spectators: watch invites and the people watching a world.

An invite now says whether it lets someone play or only watch. Existing
invites are for playing.
"""

from alembic import op
import sqlalchemy as sa


revision = "9c4f0e2b7a15"
down_revision = "7b3e91c4d2a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A plain ADD COLUMN, so it also renders as offline SQL on SQLite.
    op.add_column("world_invites", sa.Column("role", sa.String(10), nullable=False, server_default="player"))

    op.create_table(
        "world_spectators",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("world_id", "user_id", name="uq_world_spectators_world_user"),
    )
    op.create_index("ix_world_spectators_world_id", "world_spectators", ["world_id"])
    op.create_index("ix_world_spectators_user_id", "world_spectators", ["user_id"])


def downgrade() -> None:
    op.drop_table("world_spectators")
    with op.batch_alter_table("world_invites") as batch:
        batch.drop_column("role")
