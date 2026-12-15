"""add booker_talks and contract_renewals.agent_line: wrestler players talk to their booker

Revision ID: a5c8e1f4b7d9
Revises: f4b7d0a3e6c8
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "a5c8e1f4b7d9"
down_revision = "f4b7d0a3e6c8"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "booker_talks",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("talk_date", sa.String(length=10), nullable=False),
        sa.Column("ask", sa.String(length=20), nullable=False),
        sa.Column("target_wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=True),
        sa.Column("championship_id", sa.String(), sa.ForeignKey("championships.id"), nullable=True),
        sa.Column("words", sa.Text(), nullable=True),
        sa.Column("pitch_score", sa.Integer(), nullable=True),
        sa.Column("intent_id", sa.String(), sa.ForeignKey("wrestler_intents.id"), nullable=True),
        sa.Column("reply", sa.Text(), nullable=True),
        sa.Column("voiced_by_ai", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_booker_talks_world_id", "booker_talks", ["world_id"])
    op.create_index("ix_booker_talks_federation_id", "booker_talks", ["federation_id"])
    op.create_index("ix_booker_talks_wrestler_id", "booker_talks", ["wrestler_id"])
    with op.batch_alter_table("contract_renewals") as batch:
        batch.add_column(sa.Column("agent_line", sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table("contract_renewals") as batch:
        batch.drop_column("agent_line")
    op.drop_index("ix_booker_talks_wrestler_id", table_name="booker_talks")
    op.drop_index("ix_booker_talks_federation_id", table_name="booker_talks")
    op.drop_index("ix_booker_talks_world_id", table_name="booker_talks")
    op.drop_table("booker_talks")
