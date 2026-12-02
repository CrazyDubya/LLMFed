"""Add persisted promoter brackets and their booked bouts."""

from alembic import op
import sqlalchemy as sa


revision = "534816a06cd9"
down_revision = "c1122184ea79"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "promoter_tournaments",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("bracket", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
    )
    op.create_index("ix_promoter_tournaments_world_id", "promoter_tournaments", ["world_id"])
    op.create_index("ix_promoter_tournaments_federation_id", "promoter_tournaments", ["federation_id"])
    op.create_table(
        "tournament_bout_bookings",
        sa.Column("id", sa.String(), sa.ForeignKey("matches.id"), primary_key=True),
        sa.Column("tournament_id", sa.String(), sa.ForeignKey("promoter_tournaments.id"), nullable=False),
        sa.Column("show_id", sa.String(), sa.ForeignKey("shows.id"), nullable=False),
        sa.Column("bout_id", sa.String(), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=True),
    )
    op.create_index("ix_tournament_bout_bookings_tournament_id", "tournament_bout_bookings", ["tournament_id"])
    op.create_index("ix_tournament_bout_bookings_show_id", "tournament_bout_bookings", ["show_id"])


def downgrade() -> None:
    op.drop_table("tournament_bout_bookings")
    op.drop_table("promoter_tournaments")
