"""Add bot seats: outside AI agents playing a promoter seat with a scoped token."""

from alembic import op
import sqlalchemy as sa


revision = "e5c1a9d3b7f2"
down_revision = "d2b7e4c9a1f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bot_seats",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False, unique=True),
        sa.Column("player_id", sa.String(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("created_by_user_id", sa.String(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("token_hint", sa.String(16), nullable=False),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_bot_seats_world_id", "bot_seats", ["world_id"])
    op.create_index("ix_bot_seats_token_hash", "bot_seats", ["token_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_bot_seats_token_hash", table_name="bot_seats")
    op.drop_index("ix_bot_seats_world_id", table_name="bot_seats")
    op.drop_table("bot_seats")
