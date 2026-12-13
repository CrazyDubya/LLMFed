"""Add pick'em picks: calls on who wins a match on an upcoming show."""

from alembic import op
import sqlalchemy as sa


revision = "f7d2b8e4a6c1"
down_revision = "e5c1a9d3b7f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pickem_picks",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("show_id", sa.String(), sa.ForeignKey("shows.id"), nullable=False),
        sa.Column("match_id", sa.String(), sa.ForeignKey("matches.id"), nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("underdog", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("result", sa.String(10), nullable=True),
        sa.Column("points", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("match_id", "user_id", name="uq_pickem_picks_match_user"),
    )
    for column in ("world_id", "show_id", "match_id", "user_id"):
        op.create_index(f"ix_pickem_picks_{column}", "pickem_picks", [column])


def downgrade() -> None:
    for column in ("user_id", "match_id", "show_id", "world_id"):
        op.drop_index(f"ix_pickem_picks_{column}", table_name="pickem_picks")
    op.drop_table("pickem_picks")
