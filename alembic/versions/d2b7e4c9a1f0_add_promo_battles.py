"""Add promo battles and the promo judge's verdict on written promos."""

from alembic import op
import sqlalchemy as sa


revision = "d2b7e4c9a1f0"
down_revision = "c8d4f2a6e913"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("promos") as batch:
        batch.add_column(sa.Column("judge_score", sa.Float(), nullable=True))
        batch.add_column(sa.Column("judge_reason", sa.Text(), nullable=True))
        batch.add_column(sa.Column("judge_source", sa.String(10), nullable=True))
    op.create_table(
        "promo_battles",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("challenger_wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("opponent_wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("challenger_promo_id", sa.String(), sa.ForeignKey("promos.id"), nullable=False),
        sa.Column("response_promo_id", sa.String(), sa.ForeignKey("promos.id"), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("challenger_score", sa.Float(), nullable=True),
        sa.Column("opponent_score", sa.Float(), nullable=True),
        sa.Column("winner_wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=True),
        sa.Column("verdict", sa.Text(), nullable=True),
        sa.Column("effects", sa.JSON(), nullable=True),
        sa.Column("started_tick", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expires_tick", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("game_date", sa.String(10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_promo_battles_world_id", "promo_battles", ["world_id"])
    op.create_index("ix_promo_battles_world_status", "promo_battles", ["world_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_promo_battles_world_status", table_name="promo_battles")
    op.drop_index("ix_promo_battles_world_id", table_name="promo_battles")
    op.drop_table("promo_battles")
    with op.batch_alter_table("promos") as batch:
        batch.drop_column("judge_source")
        batch.drop_column("judge_reason")
        batch.drop_column("judge_score")
