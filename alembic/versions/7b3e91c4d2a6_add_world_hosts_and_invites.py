"""Add world hosts and invite codes.

A world's host is the user who runs it. Existing worlds get the user behind
their earliest player, so whoever started a world stays its host.
"""

from alembic import op
import sqlalchemy as sa


revision = "7b3e91c4d2a6"
down_revision = "2ad71a0cb6e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A plain ADD COLUMN with no constraint, so it also renders as offline SQL on SQLite.
    op.add_column("worlds", sa.Column("host_user_id", sa.String(), nullable=True))
    op.create_index("ix_worlds_host_user_id", "worlds", ["host_user_id"])

    op.execute(
        """
        UPDATE worlds SET host_user_id = (
            SELECT players.user_id FROM players
            WHERE players.world_id = worlds.id
            ORDER BY players.created_at, players.id
            LIMIT 1
        )
        WHERE host_user_id IS NULL
        """
    )

    op.create_table(
        "world_invites",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("created_by_user_id", sa.String(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("uses", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_world_invites_world_id", "world_invites", ["world_id"])
    op.create_index("ix_world_invites_code", "world_invites", ["code"], unique=True)


def downgrade() -> None:
    op.drop_table("world_invites")
    op.drop_index("ix_worlds_host_user_id", table_name="worlds")
    with op.batch_alter_table("worlds") as batch:
        batch.drop_column("host_user_id")
