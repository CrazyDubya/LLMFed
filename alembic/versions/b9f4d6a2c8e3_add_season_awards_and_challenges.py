"""Add season awards, award votes and seasonal challenges."""

from alembic import op
import sqlalchemy as sa


revision = "b9f4d6a2c8e3"
down_revision = "a8e3c5f1d9b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "season_awards",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("nominees", sa.JSON(), nullable=False),
        sa.Column("winner_id", sa.String(), nullable=True),
        sa.Column("winner_label", sa.String(200), nullable=True),
        sa.Column("tally", sa.JSON(), nullable=True),
        sa.Column("nominated_date", sa.String(10), nullable=True),
        sa.Column("awarded_date", sa.String(10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("world_id", "year", "category", name="uq_season_awards_year_category"),
    )
    op.create_index("ix_season_awards_world_id", "season_awards", ["world_id"])

    op.create_table(
        "season_award_votes",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("award_id", sa.String(), sa.ForeignKey("season_awards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("nominee_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("award_id", "user_id", name="uq_season_award_votes_award_user"),
    )
    op.create_index("ix_season_award_votes_world_id", "season_award_votes", ["world_id"])
    op.create_index("ix_season_award_votes_award_id", "season_award_votes", ["award_id"])
    op.create_index("ix_season_award_votes_user_id", "season_award_votes", ["user_id"])

    op.create_table(
        "season_challenges",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("target", sa.Integer(), nullable=False),
        sa.Column("baseline", sa.JSON(), nullable=False),
        sa.Column("picked_date", sa.String(10), nullable=False),
        sa.Column("completed_date", sa.String(10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("world_id", "federation_id", "year", "key", name="uq_season_challenges_fed_year_key"),
    )
    op.create_index("ix_season_challenges_world_id", "season_challenges", ["world_id"])
    op.create_index("ix_season_challenges_federation_id", "season_challenges", ["federation_id"])


def downgrade() -> None:
    op.drop_index("ix_season_challenges_federation_id", table_name="season_challenges")
    op.drop_index("ix_season_challenges_world_id", table_name="season_challenges")
    op.drop_table("season_challenges")
    op.drop_index("ix_season_award_votes_user_id", table_name="season_award_votes")
    op.drop_index("ix_season_award_votes_award_id", table_name="season_award_votes")
    op.drop_index("ix_season_award_votes_world_id", table_name="season_award_votes")
    op.drop_table("season_award_votes")
    op.drop_index("ix_season_awards_world_id", table_name="season_awards")
    op.drop_table("season_awards")
