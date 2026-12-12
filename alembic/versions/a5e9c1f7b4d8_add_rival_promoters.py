"""Add rival promoters, their regard for player promotions, their talks and invasions."""

from alembic import op
import sqlalchemy as sa


revision = "a5e9c1f7b4d8"
down_revision = "f4d8b0e6a3c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rival_promoters",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("style", sa.String(12), nullable=False),
        sa.Column("catchphrase", sa.String(160), nullable=False),
        sa.Column("respects", sa.String(80), nullable=False),
        sa.Column("despises", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("federation_id", name="uq_rival_promoter_federation"),
    )
    op.create_index("ix_rival_promoters_world_id", "rival_promoters", ["world_id"])

    op.create_table(
        "rival_standings",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rival_federation_id", sa.String(), sa.ForeignKey("game_federations.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("player_federation_id", sa.String(), sa.ForeignKey("game_federations.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("regard", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("grudges", sa.JSON(), nullable=False),
        sa.Column("truce_until", sa.String(10), nullable=True),
        sa.Column("last_invasion_date", sa.String(10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("rival_federation_id", "player_federation_id", name="uq_rival_standing"),
    )
    op.create_index("ix_rival_standings_world_id", "rival_standings", ["world_id"])
    op.create_index("ix_rival_standings_player_federation_id", "rival_standings", ["player_federation_id"])

    op.create_table(
        "rival_talks",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rival_federation_id", sa.String(), sa.ForeignKey("game_federations.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("player_federation_id", sa.String(), sa.ForeignKey("game_federations.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("game_date", sa.String(10), nullable=False),
        sa.Column("approach", sa.String(20), nullable=False),
        sa.Column("words", sa.Text(), nullable=True),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("regard_change", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reply", sa.Text(), nullable=False),
        sa.Column("voiced_by_ai", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_rival_talks_world_id", "rival_talks", ["world_id"])
    op.create_index("ix_rival_talks_player_federation_id", "rival_talks", ["player_federation_id"])

    op.create_table(
        "invasions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("invader_federation_id", sa.String(), sa.ForeignKey("game_federations.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("target_federation_id", sa.String(), sa.ForeignKey("game_federations.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("show_id", sa.String(), sa.ForeignKey("shows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("wrestler_ids", sa.JSON(), nullable=False),
        sa.Column("planned_date", sa.String(10), nullable=False),
        sa.Column("show_date", sa.String(10), nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("response", sa.String(20), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="planned"),
        sa.Column("succeeded", sa.Boolean(), nullable=True),
        sa.Column("effects", sa.JSON(), nullable=True),
        sa.Column("news_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    for col in ("world_id", "invader_federation_id", "target_federation_id", "show_id"):
        op.create_index(f"ix_invasions_{col}", "invasions", [col])


def downgrade() -> None:
    for col in ("world_id", "invader_federation_id", "target_federation_id", "show_id"):
        op.drop_index(f"ix_invasions_{col}", table_name="invasions")
    op.drop_table("invasions")
    op.drop_index("ix_rival_talks_player_federation_id", table_name="rival_talks")
    op.drop_index("ix_rival_talks_world_id", table_name="rival_talks")
    op.drop_table("rival_talks")
    op.drop_index("ix_rival_standings_player_federation_id", table_name="rival_standings")
    op.drop_index("ix_rival_standings_world_id", table_name="rival_standings")
    op.drop_table("rival_standings")
    op.drop_index("ix_rival_promoters_world_id", table_name="rival_promoters")
    op.drop_table("rival_promoters")
