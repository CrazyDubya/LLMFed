"""Add wrestler intents: requests a booker grants or denies."""

from alembic import op
import sqlalchemy as sa


revision = "7b3e9d21c4a6"
down_revision = "534816a06cd9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wrestler_intents",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("intent_type", sa.String(30), nullable=False),
        sa.Column("target_wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=True),
        sa.Column("championship_id", sa.String(), sa.ForeignKey("championships.id"), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("created_date", sa.String(10), nullable=False),
        sa.Column("resolved_date", sa.String(10), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_wrestler_intents_world_id", "wrestler_intents", ["world_id"])
    op.create_index("ix_wrestler_intents_federation_id", "wrestler_intents", ["federation_id"])
    op.create_index("ix_wrestler_intents_wrestler_id", "wrestler_intents", ["wrestler_id"])
    op.create_index("ix_wrestler_intents_status", "wrestler_intents", ["status"])


def downgrade() -> None:
    op.drop_table("wrestler_intents")
