"""add played matches (a wrestler player calls their own match)

Revision ID: d8f3b5c1e7a2
Revises: c7e2a4b9d1f6
"""
from alembic import op
import sqlalchemy as sa

revision = "d8f3b5c1e7a2"
down_revision = "c7e2a4b9d1f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "played_matches",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("match_id", sa.String(), sa.ForeignKey("matches.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("beats", sa.JSON(), nullable=False),
        sa.Column("edge", sa.Integer(), nullable=False),
        sa.Column("crowd", sa.Integer(), nullable=False),
        sa.Column("used", sa.Boolean(), nullable=False),
        sa.Column("started_date", sa.String(length=10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("match_id", "wrestler_id", name="uq_played_match_wrestler"),
    )
    op.create_index("ix_played_matches_world_id", "played_matches", ["world_id"])
    op.create_index("ix_played_matches_match_id", "played_matches", ["match_id"])
    op.create_index("ix_played_matches_wrestler_id", "played_matches", ["wrestler_id"])


def downgrade() -> None:
    op.drop_index("ix_played_matches_wrestler_id", table_name="played_matches")
    op.drop_index("ix_played_matches_match_id", table_name="played_matches")
    op.drop_index("ix_played_matches_world_id", table_name="played_matches")
    op.drop_table("played_matches")
